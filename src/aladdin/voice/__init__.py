"""Voice conversation interface for Aladdin AI M6.

Provides a modular, replaceable voice interface that sends recognized text
to Aladdin Core and receives response text for speech output. Keeps the Core
independent of audio devices and voice vendors.

Design principles:
- Push-to-talk as initial safe mode (not always-on)
- Fail-closed: if voice engine fails, fall back to text conversation
- Tool permissions stay with Core; voice has no confirmation of its own
- No continuous ambient audio streaming
"""

from __future__ import annotations

import logging
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from aladdin.core import AladdinCore, create_core


logger = logging.getLogger(__name__)


class VoiceStatus(Enum):
    """Current voice system status."""

    OK = "ok"
    DISABLED = "disabled"
    ENABLED = "enabled"
    LISTENING = "listening"
    SPEAKING = "speaking"
    ERROR = "error"


@dataclass
class VoiceConfig:
    """Configuration for voice conversation system."""

    # Whether voice may be turned on at all. While False, enable() is refused.
    enabled: bool = False

    # TTS engine configuration
    tts_engine: str = "pyttsx3"  # the only engine; any other name is refused
    tts_voice_id: str | None = None  # None = use default
    tts_rate: int = 200  # words per minute
    tts_volume: float = 1.0  # 0.0 to 1.0

    # Listening limits, passed to the SpeechListener
    stt_timeout: float = 5.0  # seconds to listen (push-to-talk)
    phrase_time_limit: float | None = 10.0  # max seconds of speech


@dataclass
class VoiceResult:
    """Result of a voice operation."""

    status: VoiceStatus
    text: str | None = None
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class VoiceAudit:
    """Audit trail for voice operation."""

    timestamp: float
    action: str  # "enable", "disable", "listen", "speak", "error"
    success: bool
    error: str | None = None
    session_id: str | None = None


class VoiceInterface(ABC):
    """Abstract base class for voice conversation interfaces.

    Concrete implementations must implement all abstract methods.
    The interface is designed to be replaceable — a different voice
    technology stack can be substituted by implementing the same interface.
    """

    @abstractmethod
    def enable(self) -> VoiceResult:
        """Enable the voice system.

        Returns:
            VoiceResult with status and any error message
        """
        pass

    @abstractmethod
    def disable(self) -> VoiceResult:
        """Disable the voice system.

        Returns:
            VoiceResult with status and any error message
        """
        pass

    @abstractmethod
    def is_enabled(self) -> bool:
        """Check if the voice system is currently enabled."""
        pass

    @abstractmethod
    def push_to_talk(self, timeout: float | None = None) -> VoiceResult:
        """Push-to-talk: listen for speech, recognize it, return text.

        This is the primary mode for voice interaction in V1 — user presses
        a key/clicks a button, speaks, and the system recognizes and processes
        the command. No continuous listening.

        Args:
            timeout: Maximum seconds to listen (None uses config default)

        Returns:
            VoiceResult with recognized text or error
        """
        pass

    @abstractmethod
    def speak(self, text: str) -> VoiceResult:
        """Convert text to speech. Returns when the speech has finished.

        Args:
            text: The text to speak

        Returns:
            VoiceResult with status and any error message
        """
        pass

    @abstractmethod
    def stop(self) -> VoiceResult:
        """Stop any ongoing speech output.

        Returns:
            VoiceResult with status
        """
        pass

    @abstractmethod
    def get_resource_usage(self) -> dict[str, Any]:
        """Get the voice status, limits and provider. Nothing is measured.

        Returns:
            Dictionary of status values
        """
        pass

    @abstractmethod
    def get_last_audit(self) -> list[VoiceAudit]:
        """Get the audit trail of voice operations.

        Returns:
            List of VoiceAudit entries
        """
        pass


class PyTtsx3TtsAdapter:
    """pyttsx3-based TTS adapter — local, free, Microsoft SAPI5 voices.

    Selected for M6 because:
    - Completely offline — no cloud dependency
    - Zero cost — MIT-licensed, no paid APIs
    - Good quality voices included with Windows
    - Well-established Python wrapper with stable API
    - Proven in testing (2 voices: David, Zira)
    """

    def __init__(self, config: VoiceConfig) -> None:
        self._config = config
        self._engine: Any | None = None
        self._voice_id: str | None = None
        self._initialized = False

    # ---- Initialization ----

    def initialize(self) -> VoiceResult:
        """Initialize the pyttsx3 engine.

        Returns:
            VoiceResult with status
        """
        if self._config.tts_engine != "pyttsx3":
            return VoiceResult(
                status=VoiceStatus.ERROR,
                error=f"Unknown speech engine: {self._config.tts_engine}",
            )
        try:
            import pyttsx3  # optional package, loaded only when speech is used
        except ImportError:
            return VoiceResult(
                status=VoiceStatus.ERROR,
                error="Speaking is not available: the pyttsx3 package is not installed",
            )

        try:
            self._engine = pyttsx3.init()
            self._engine.setProperty("rate", self._config.tts_rate)
            self._engine.setProperty("volume", self._config.tts_volume)

            # Select voice
            voices = self._engine.getProperty("voices")
            if self._config.tts_voice_id:
                # Try to find the specified voice
                for voice in voices:
                    if self._config.tts_voice_id in voice.id:
                        self._engine.setProperty("voice", voice.id)
                        self._voice_id = self._config.tts_voice_id
                        break
                else:
                    logger.warning(
                        f"Specified TTS voice ID '{self._config.tts_voice_id}' not found; using default"
                    )
            elif len(voices) > 0:
                # Use the first available voice (Microsoft David by default)
                self._engine.setProperty("voice", voices[0].id)
                self._voice_id = voices[0].id

            self._initialized = True
            return VoiceResult(
                status=VoiceStatus.OK,
                metadata={"voices_available": len(voices), "voice_id": self._voice_id},
            )
        except Exception as e:
            logger.error(f"TTS initialization failed: {e}")
            return VoiceResult(
                status=VoiceStatus.ERROR,
                error=f"TTS initialization failed: {e}",
            )

    # ---- Speaking ----

    def speak(self, text: str) -> VoiceResult:
        """Convert text to speech. Returns when the speech has finished.

        Args:
            text: The text to speak

        Returns:
            VoiceResult with status
        """
        if not self._initialized:
            # Lazy initialization
            init_result = self.initialize()
            if init_result.status != VoiceStatus.OK:
                return init_result

        try:
            if not text or not text.strip():
                return VoiceResult(
                    status=VoiceStatus.ERROR,
                    error="Empty text provided to speak()",
                )

            self._engine.say(text)
            self._engine.runAndWait()

            return VoiceResult(
                status=VoiceStatus.OK,
                metadata={
                    "text_length": len(text),
                    "voice_id": self._voice_id,
                },
            )
        except Exception as e:
            logger.error(f"TTS speak failed: {e}")
            return VoiceResult(
                status=VoiceStatus.ERROR,
                error=f"TTS speak failed: {e}",
            )

    def stop(self) -> VoiceResult:
        """Stop any ongoing speech output.

        Returns:
            VoiceResult with status
        """
        try:
            if self._engine:
                # pyttsx3 doesn't have a direct stop, but we can skip to end
                self._engine.stop()
            return VoiceResult(status=VoiceStatus.OK)
        except Exception as e:
            logger.error(f"TTS stop failed: {e}")
            return VoiceResult(status=VoiceStatus.ERROR, error=f"TTS stop failed: {e}")


class SpeechListener(ABC):
    """Turns speech into text on this computer. Aladdin includes none yet.

    An implementation must never send audio anywhere (the owner has not allowed
    it), and must not open the microphone before ``listen`` is called.
    """

    name: str = "local"

    @abstractmethod
    def listen(
        self, timeout: float, phrase_time_limit: float | None, cancelled: threading.Event
    ) -> VoiceResult:
        """Record one phrase, close the microphone and return the text or an error.

        Stop and close the microphone as soon as ``cancelled`` is set.
        """


class VoiceSystem(VoiceInterface):
    """Concrete voice system implementing the VoiceInterface.

    Combines a TTS adapter and an optional local listener into a coherent voice
    conversation system. Designed for push-to-talk V1 usage.

    Key properties:
    - Core-independent: the TTS adapter and the listener can be swapped without changing Core
    - Fail-closed: errors reported, never fabricated
    - Push-to-talk only: no continuous listening
    - Integrates with Aladdin Core for LLM processing
    - Conversation context preserved across voice turns
    """

    def __init__(
        self,
        config: VoiceConfig,
        core: AladdinCore | None = None,
        listener: SpeechListener | None = None,
    ) -> None:
        self._config = config
        self._core = core or create_core()
        self._tts_adapter: PyTtsx3TtsAdapter | None = None  # created on first use
        self._listener = listener
        self._audit: list[VoiceAudit] = []
        self._last_session_id: str | None = None

        # The lock protects the fields below. It is never held while listening,
        # thinking or speaking, so disable() always works at once.
        self._lock = threading.Lock()
        self._enabled = False
        self._is_listening = False
        self._is_speaking = False
        self._core_busy = False
        # Set by disable(). Each enable() makes a new one, so work that started
        # before a disable() stays cancelled even if voice is enabled again.
        self._cancelled = threading.Event()

    @property
    def _status(self) -> VoiceStatus:
        if not self._enabled:
            return VoiceStatus.DISABLED
        if self._is_speaking:
            return VoiceStatus.SPEAKING
        return VoiceStatus.LISTENING if self._is_listening else VoiceStatus.ENABLED

    # ---- Records ----

    def _record(self, action: str, error: str | None = None) -> None:
        self._audit.append(
            VoiceAudit(
                timestamp=time.time(),
                action=action,
                success=error is None,
                error=error,
                session_id=self._last_session_id,
            )
        )

    def _refuse(self, action: str, error: str, failure_type: str) -> VoiceResult:
        """Record a refusal or failure and return it."""
        self._record(action, error)
        return VoiceResult(
            status=VoiceStatus.ERROR, error=error, metadata={"failure_type": failure_type}
        )

    # ---- VoiceInterface implementation ----

    def enable(self) -> VoiceResult:
        """Turn voice on, for speaking, listening or both.

        Never opens the microphone. The metadata says which parts are available.
        """
        if not self._config.enabled:
            return self._refuse("enable", "Voice is turned off in the settings", "disabled")

        with self._lock:
            if self._enabled:
                return VoiceResult(status=VoiceStatus.OK)
            attempt = self._cancelled = threading.Event()

        adapter = PyTtsx3TtsAdapter(self._config)
        speaking = adapter.initialize()
        can_speak = speaking.status == VoiceStatus.OK
        if not can_speak and self._listener is None:
            return self._refuse("enable", speaking.error or "Speaking failed", "not_available")

        with self._lock:
            current = self._cancelled is attempt and not attempt.is_set()
            if current:
                self._tts_adapter = adapter if can_speak else None
                self._enabled = True
        if not current:
            return self._refuse("enable", "Voice was turned off", "cancelled")

        self._record("enable")
        logger.info("Voice system enabled")
        return VoiceResult(
            status=VoiceStatus.OK,
            metadata={"speaking": can_speak, "listening": self._listener is not None},
        )

    def disable(self) -> VoiceResult:
        """Turn voice off and cancel any listening, answer or speech in progress."""
        with self._lock:
            self._enabled = False
            self._cancelled.set()
            core_busy = self._core_busy
        if core_busy:
            self._core.cancel()
        self.stop()
        self._record("disable")
        logger.info("Voice system disabled")
        return VoiceResult(status=VoiceStatus.OK)

    def is_enabled(self) -> bool:
        """Check if the voice system is currently enabled."""
        return self._enabled

    def push_to_talk(self, timeout: float | None = None) -> VoiceResult:
        """Listen for one phrase, send the text to Core and speak the answer.

        Args:
            timeout: Maximum seconds to wait for speech (None uses config default)

        Returns:
            VoiceResult with the recognized text, and Core's answer in the metadata.
            If only speaking failed, the status is ERROR but both are still there.
        """
        with self._lock:
            refusal = None
            if not self._enabled:
                refusal = ("Voice is disabled", "disabled")
            elif self._listener is None:
                refusal = (
                    "Listening is not available: no local speech recognition is installed",
                    "not_available",
                )
            elif self._is_listening:
                refusal = ("Voice is already listening", "busy")
            else:
                self._is_listening = True
                cancelled = self._cancelled
        if refusal is not None:
            return self._refuse("listen", *refusal)

        try:
            return self._listen_and_answer(timeout, cancelled)
        finally:
            with self._lock:
                self._is_listening = False
                self._core_busy = False

    def _listen_and_answer(
        self, timeout: float | None, cancelled: threading.Event
    ) -> VoiceResult:
        try:
            heard = self._listener.listen(
                self._config.stt_timeout if timeout is None else timeout,
                self._config.phrase_time_limit,
                cancelled,
            )
        except Exception as e:
            logger.error(f"Listening failed: {type(e).__name__}")
            return self._refuse("listen", f"Listening failed: {type(e).__name__}", "unexpected")

        with self._lock:
            stopped = cancelled.is_set()
            usable = heard.status == VoiceStatus.OK and bool(heard.text)
            self._core_busy = usable and not stopped
        if stopped:
            return self._refuse("listen", "Voice was turned off", "cancelled")
        if not usable:
            self._record("listen", heard.error or "Nothing was heard")
            return heard
        logger.info(f"Speech recognized ({len(heard.text)} characters)")

        try:
            response = self._core.process_message(heard.text)
        except Exception as e:
            if cancelled.is_set():
                return self._refuse("listen", "Voice was turned off", "cancelled")
            logger.error(f"Core processing failed: {e}")
            return self._refuse("listen", f"Core processing failed: {e}", "processing_error")
        finally:
            with self._lock:
                self._core_busy = False
        if cancelled.is_set():
            return self._refuse("listen", "Voice was turned off", "cancelled")

        session = self._core.get_current_session()
        if session:
            self._last_session_id = session.session.id
        self._record("listen")

        speech = self._speak(response.text, cancelled)
        return VoiceResult(
            status=speech.status,
            text=heard.text,
            error=speech.error,
            metadata={
                "response_text": response.text,
                "model": response.model,
                "provider": response.provider,
                "core_status": self._status.value,
            },
        )

    def speak(self, text: str) -> VoiceResult:
        """Convert text to speech. Refused while voice is disabled."""
        return self._speak(text, self._cancelled)

    def _speak(self, text: str, cancelled: threading.Event) -> VoiceResult:
        with self._lock:
            refusal = None
            if not self._enabled or cancelled.is_set():
                refusal = ("Voice is disabled", "disabled")
            elif self._tts_adapter is None:
                refusal = ("Speaking is not available", "not_available")
            elif self._is_speaking:
                refusal = ("Voice is already speaking", "busy")
            else:
                self._is_speaking = True
                adapter = self._tts_adapter
        if refusal is not None:
            return self._refuse("speak", *refusal)

        try:
            result = adapter.speak(text)
        finally:
            with self._lock:
                self._is_speaking = False
        self._record("speak", result.error)
        return result

    def stop(self) -> VoiceResult:
        """Stop any ongoing speech output. Never turns voice on."""
        adapter = self._tts_adapter
        result = adapter.stop() if adapter else VoiceResult(status=VoiceStatus.OK)
        self._record("stop", result.error)
        return result

    def get_resource_usage(self) -> dict[str, Any]:
        """Get the voice status, limits and provider. Nothing is measured.

        Returns:
            Dictionary of status values
        """
        usage: dict[str, Any] = {
            "status": self._status.value,
            "tts_engine": "pyttsx3",
            "stt_engine": self._listener.name if self._listener else "none",
            "is_listening": self._is_listening,
        }

        # Add STT resource metrics if available
        if self._listener:
            usage["stt_timeout"] = self._config.stt_timeout
            usage["stt_phrase_time_limit"] = self._config.phrase_time_limit

        # Add Core resource info if available
        try:
            provider_status = self._core.get_provider_status()
            usage["provider_status"] = provider_status.value
            usage["provider_name"] = self._core.provider.name
        except Exception:
            pass

        return usage

    def get_last_audit(self) -> list[VoiceAudit]:
        """Get the audit trail of voice operations.

        Returns:
            List of VoiceAudit entries
        """
        return self._audit.copy()


def create_voice_system(
    config: VoiceConfig | None = None,
    core: Any | None = None,
    listener: SpeechListener | None = None,
) -> VoiceSystem:
    """Factory function to create a VoiceSystem instance.

    Args:
        config: Voice configuration. If None, uses default VoiceConfig().
        core: AladdinCore instance. If None, creates one using create_core().
        listener: Local speech recognition. If None, listening is refused.

    Returns:
        Configured VoiceSystem instance.
    """
    if config is None:
        config = VoiceConfig()
    return VoiceSystem(config=config, core=core, listener=listener)
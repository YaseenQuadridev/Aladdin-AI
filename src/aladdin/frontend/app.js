// =============================================================================
// Aladdin Frontend — Application Logic (vanilla JS, Canvas particles)
// Connects to Aladdin Core backend via HTTP API
// =============================================================================

(() => {
  'use strict';

  // -------------------------------------------------------------------------
  // Configuration — these map to the backend Aladdin configuration
  // -------------------------------------------------------------------------
  const CONFIG = {
    backendBase: 'http://127.0.0.1:8000', // Aladdin Core API base URL
    wsBase: 'ws://127.0.0.1:8000',         // WebSocket for real-time events (fallback to fetch)
    particle: {
      count: 200,           // Number of particles (reduced for ARM64 Snapdragon)
      maxVelocity: 1.5,
      baseSize: 1.5,
      maxSize: 4,
      color: '#00d4aa',
    },
    states: {
      idle:       { particleColor: '#00d4aa', opacity: 0.3, velocityMultiplier: 1.0 },
      listening:  { particleColor: '#ffa502', opacity: 0.5, velocityMultiplier: 1.5 },
      thinking:   { particleColor: '#ff6b6b', opacity: 0.4, velocityMultiplier: 0.8 },
      speaking:   { particleColor: '#00d4aa', opacity: 0.6, velocityMultiplier: 1.2, speakingBands: true },
    },
    reducedMotion: false,
  };

  // -------------------------------------------------------------------------
  // DOM elements
  // -------------------------------------------------------------------------
  const canvas = document.getElementById('particleCanvas');
  const ctx = canvas.getContext('2d', { willReadFrequently: false });
  const overlay = document.getElementById('overlay');
  const statusBar = document.getElementById('statusBar');
  const providerStatus = document.getElementById('providerStatus');
  const modelStatus = document.getElementById('modelStatus');
  const stateStatus = document.getElementById('stateStatus');
  const micControl = document.getElementById('micControl');
  const micIcon = document.getElementById('micIcon');
  const micLabel = document.getElementById('micLabel');
  const transcriptBody = document.getElementById('transcriptMessages');
  const textInput = document.getElementById('userInput');
  const sendButton = document.getElementById('sendButton');
  const providerSelect = document.getElementById('providerSelect');
  const modelLabel = document.getElementById('modelLabel');
  const sttSelect = document.getElementById('sttSelect');
  const ttsSelect = document.getElementById('ttsSelect');
  const voiceSelect = document.getElementById('voiceSelect');
  const volumeRange = document.getElementById('volumeRange');
  const volumeValue = document.getElementById('volumeValue');
  const speedRange = document.getElementById('speedRange');
  const speedValue = document.getElementById('speedValue');
  const connStatusText = document.getElementById('connStatusText');
// -------------------------------------------------------------------------
// Chat DOM elements — ChatGPT-inspired layout
// -------------------------------------------------------------------------
const sidebar = document.getElementById('sidebar');
const topBar = document.getElementById('topBar');
const chatMain = document.getElementById('chatMain');
const sidebarToggle = document.getElementById('sidebarToggle');
const composerContainer = document.getElementById('composerContainer');
const composerInput = document.getElementById('userInput');
const micButton = document.getElementById('micButton');
const ttsToggle = document.getElementById('ttsToggle');
const ttsCheckbox = document.getElementById('ttsCheckbox');

  // -------------------------------------------------------------------------
  // Application state
  // -------------------------------------------------------------------------
  let state = {
    // Conversation history: [{role: 'user'|'assistant', content: string, timestamp}]
    conversation: [],
    // Current backend provider
    provider: 'local',
    // Current model
    model: 'qwen3:1.7b',
    // Audio context for microphone capture and analysis
    audioContext: null,
    microphone: null,
    analyser: null,
    isListening: false,
    isProcessing: false,
    // Visual state
    visualState: 'idle',          // idle | listening | thinking | speaking
    // Particle system
    particles: [],
    // Audio data for reactivity
    recentAmplitude: 0,
    recentFreqBands: [0, 0, 0, 0],
  };

  // -------------------------------------------------------------------------
  // Canvas sizing — resize to fill viewport
  // -------------------------------------------------------------------------
  function resizeCanvas() {
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
  }
  window.addEventListener('resize', resizeCanvas);
  resizeCanvas();

  // -------------------------------------------------------------------------
  // Particle system
  // -------------------------------------------------------------------------
  class Particle {
    constructor() {
      this.x = Math.random() * canvas.width;
      this.y = Math.random() * canvas.height;
      this.vx = (Math.random() - 0.5) * CONFIG.particle.maxVelocity;
      this.vy = (Math.random() - 0.5) * CONFIG.particle.maxVelocity;
      this.size = CONFIG.particle.baseSize + Math.random() * (CONFIG.particle.maxSize - CONFIG.particle.baseSize);
      this.phase = Math.random() * Math.PI * 2;
      this.wobble = Math.random() * 0.02;
    }

    update(dt, amplitude, freqBands) {
      // Base movement: gentle drifting
      const baseSpeed = dt * 30;
      this.x += this.vx * baseSpeed * CONFIG.states[this.visualState].velocityMultiplier;
      this.y += this.vy * baseSpeed * CONFIG.states[this.visualState].velocityMultiplier;

      // Wobble/phase animation
      this.phase += this.wobble * dt;
      const wobbleX = Math.sin(this.phase) * 0.5;
      const wobbleY = Math.cos(this.phase * 0.7) * 0.5;

      // Amplitude-based perturbation (LISTENING/SPEAKING)
      if (amplitude > 0.1) {
        const perturbation = amplitude * 50 * CONFIG.states[this.visualState].velocityMultiplier;
        const angle = Math.atan2(this.y - (canvas.height / 2), this.x - (canvas.width / 2)) + Math.PI / 2;
        this.x += Math.cos(angle) * perturbation * 0.1;
        this.y += Math.sin(angle) * perturbation * 0.1;
      }

      // Frequency band influence (SPEAKING — analyze spectral content)
      if (CONFIG.states[this.visualState].speakingBands && freqBands) {
        freqBands.forEach((band, i) => {
          const bandInfluence = band * 20 * CONFIG.states[this.visualState].velocityMultiplier;
          const angle = (i / freqBands.length) * Math.PI * 2 + this.phase;
          this.x += Math.cos(angle) * bandInfluence * 0.01;
          this.y += Math.sin(angle) * bandInfluence * 0.01;
        });
      }

      // Wrap around edges
      if (this.x < 0) this.x = canvas.width;
      if (this.x > canvas.width) this.x = 0;
      if (this.y < 0) this.y = canvas.height;
      if (this.y > canvas.height) this.y = 0;
    }

    draw() {
      ctx.fillStyle = CONFIG.states[state.visualState].color || CONFIG.particle.color;
      ctx.globalAlpha = CONFIG.states[state.visualState].opacity || 0.3;
      ctx.beginPath();
      ctx.arc(this.x, this.y, this.size, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  function initParticles() {
    state.particles = [];
    const particleCount = Math.max(50, Math.min(CONFIG.particle.count, window.innerWidth * window.innerHeight / 2000));
    for (let i = 0; i < particleCount; i++) {
      state.particles.push(new Particle());
    }
  }

  function updateParticles(dt) {
    const amplitude = state.recentAmplitude || 0;
    const freqBands = state.recentFreqBands || [0, 0, 0, 0];

    state.particles.forEach(p => p.update(dt, amplitude, freqBands));
  }

  function drawParticles() {
    // Save state
    ctx.save();
    ctx.globalAlpha = 1;

    // Clear with subtle fade for trail effect
    ctx.fillStyle = 'rgba(0, 0, 0, 0.03)';
    ctx.fillRect(0, 0, canvas.width, canvas.height);

    // Draw all particles
    state.particles.forEach(p => p.draw());

    // Restore
    ctx.restore();
  }

  // -------------------------------------------------------------------------
  // State management
  // -------------------------------------------------------------------------
  function setVisualState(newState) {
    state.visualState = newState;
    updateStatusDisplay();
    updateParticleState();
  }

  function updateStatusDisplay() {
    const mapping = {
      idle:       { provider: 'healthy', model: state.model, text: 'Idle' },
      listening:  { provider: 'healthy', model: state.model, text: 'Listening' },
      thinking:   { provider: 'healthy', model: state.model, text: 'Thinking' },
      speaking:   { provider: 'healthy', model: state.model, text: 'Speaking' },
    };

    const s = mapping[state.visualState] || mapping.idle;
    providerStatus.textContent = `Provider: ${s.provider}`;
    providerStatus.className = `status-item ${s.provider}`;
    modelStatus.textContent = `Model: ${s.model}`;
    stateStatus.textContent = s.text;
  }

  function updateParticleState() {
    // Particle system automatically uses state.visualState in update/draw
    // This function can be extended for per-state customization
  }

  // -------------------------------------------------------------------------
  // Backend API communication
  // -------------------------------------------------------------------------
  async function api(path, options = {}) {
    const url = `${CONFIG.backendBase}${path}`;
    const headers = {};
    // If we need auth headers, they'd go here

    const init = {
      method: options.method || 'GET',
      headers: {
        'Content-Type': 'application/json',
        ...headers,
      },
      body: options.body ? JSON.stringify(options.body) : undefined,
      ...(options.signal ? { signal: options.signal } : {}),
    };

    try {
      const response = await fetch(url, init);
      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.message || `API error: ${response.status}`);
      }

      return data;
    } catch (err) {
      console.error('API error:', err);
      throw err;
    }
  }

  // -------------------------------------------------------------------------
  // Provider/model status polling
  // -------------------------------------------------------------------------
  async function pollProviderStatus() {
    try {
      const data = await api('/status');
      updateProviderUI(data);
    } catch (err) {
      // Provider unavailable — show error state
      providerStatus.textContent = 'Provider: unavailable';
      providerStatus.className = 'status-item unavailable';
      modelStatus.textContent = 'Model: —';
      stateStatus.textContent = 'Disconnected';
    }
  }

  function updateProviderUI(status) {
    if (status && status.provider) {
      providerStatus.textContent = `Provider: ${status.provider}`;
      providerStatus.className = 'status-item healthy';
    }
    if (status && status.model) {
      modelStatus.textContent = `Model: ${status.model}`;
    }
    if (status && status.status) {
      stateStatus.textContent = status.status;
    }
  }

  // -------------------------------------------------------------------------
  // Conversation management
  // -------------------------------------------------------------------------
  function addMessage(role, content, fromSystem = false) {
    const msg = { role, content, timestamp: Date.now() };
    state.conversation.push(msg);

    // Re-render transcript
    renderTranscript();

    // Auto-scroll to bottom
    transcriptBody.scrollTop = transcriptBody.scrollHeight;
  }

  function renderTranscript() {
    const container = document.getElementById('transcriptMessages');
    container.innerHTML = '';

    state.conversation.forEach((msg, i) => {
      const bubble = document.createElement('div');
      bubble.className = `message-bubble ${msg.role}-message`;
      bubble.textContent = msg.content;
      container.appendChild(bubble);
    });
  }

  // -------------------------------------------------------------------------
  // Microphone / STT handling
  // -------------------------------------------------------------------------
  let mediaStream = null;
  let scriptProcessor = null;

  async function initMicrophone() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: false,
        },
      });
      mediaStream = stream;
      document.getElementById('micControl').style.display = 'block';

      // Create audio context and analyser for visual reactivity
      const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
      state.audioContext = audioCtx;
      state.microphone = stream;

      const track = stream.getAudioTracks()[0];
      const source = audioCtx.createMediaStreamSource(stream);
      state.analyser = audioCtx.createAnalyser();
      state.analyser.fftSize = 256;
      source.connect(state.analyser);

      // Start amplitude monitoring
      startAmplitudeMonitoring(audioCtx);

      return true;
    } catch (err) {
      console.error('Microphone init error:', err);
      showNotice('Microphone access denied or unavailable');
      return false;
    }
  }

  function startAmplitudeMonitoring(audioCtx) {
    // Re-analyser node — we already have one from initMicrophone
    if (!state.analyser) return;

    const bufferLength = state.analyser.frequencyBinCount;
    const dataArray = new Uint8Array(bufferLength);

    function updateAmplitude() {
      if (!state.analyser || state.visualState !== 'listening') {
        requestAnimationFrame(updateAmplitude);
        return;
      }

      state.analyser.getByteTimeDomainData(dataArray);

      // Calculate amplitude (RMS approximation)
      let sum = 0;
      for (let i = 0; i < dataArray.length; i++) {
        const val = dataArray[i] - 128;
        sum += val * val;
      }
      state.recentAmplitude = Math.sqrt(sum / dataArray.length) / 128; // 0 to ~1

      // Calculate frequency bands
      const freqBands = [];
      const half = bufferLength / 2;
      for (let i = 0; i < half; i += 8) {
        let bandSum = 0;
        for (let j = 0; j < 8 && (i + j) < bufferLength; j++) {
          bandSum += dataArray[i + j];
        }
        freqBands.push(bandSum / 256 / 128); // normalize to 0-ish
      }
      // Pad to 4 bands
      while (freqBands.length < 4) freqBands.push(0);
      state.recentFreqBands = freqBands.slice(0, 4);

      requestAnimationFrame(updateAmplitude);
    }

    updateAmplitude();
  }

  // -------------------------------------------------------------------------
  // Text input submission
  // -------------------------------------------------------------------------
  async function submitTextMessage() {
    const text = textInput.value.trim();
    if (!text) return;

    // Add user message immediately
    addMessage('user', text);
    textInput.value = '';

    // Set state to thinking while we wait for response
    setVisualState('thinking');

    try {
      const response = await api('/process_message', {
        method: 'POST',
        body: { message: text, provider: state.provider, model: state.model },
      });

      // Add assistant response
      addMessage('assistant', response.text || response.content || String(response));

      // Play TTS if we have audio
      await playTTS(response.text || response.content || String(response));

      // Set state back to idle
      setVisualState('idle');
    } catch (err) {
      console.error('Process message error:', err);
      addMessage('assistant', `Error: ${err.message || 'Failed to process message'}`);
      setVisualState('idle');
    }
  }

  // -------------------------------------------------------------------------
  // TTS — play response text through the backend, then the frontend plays it
  // -------------------------------------------------------------------------
  async function playTTS(text) {
    if (!text) return;

    try {
      // Ask backend to synthesize speech and return audio URL
      const audioUrl = await api('/tts', {
        method: 'POST',
        body: { text, voice: voiceSelect.value, volume: volumeRange.value, speed: speedRange.value },
      });

      if (audioUrl && audioUrl.audio_url) {
        // Play the audio
        const audio = new Audio(audioUrl.audio_url);
        await audio.play();

        // While playing, set visual state to speaking and react particles
        setVisualState('speaking');

        // Wait for audio to finish, then return to idle
        audio.onended = () => {
          setVisualState('idle');
        };
      } else {
        // Fallback: just set speaking state briefly
        setVisualState('speaking');
        setTimeout(() => setVisualState('idle'), 1000);
      }
    } catch (err) {
      console.error('TTS error:', err);
      setVisualState('idle');
    }
  }

  // -------------------------------------------------------------------------
  // Push-to-talk handling
  // -------------------------------------------------------------------------
  let isPressing = false;
  let pressTimeout = null;

  function startListening() {
    if (state.isListening) return;
    state.isListening = true;

    // Initialize microphone if not already done
    initMicrophone().then(ok => {
      if (!ok) {
        state.isListening = false;
        return;
      }
    });

    setVisualState('listening');
    showNotice('Listening...');
  }

  function stopListening() {
    if (!state.isListening) return;
    state.isListening = false;

    // Stop amplitude monitoring temporarily
    if (state.analyser) {
      // The analyser keeps running but we just read it when needed
    }

    // Process what was recorded — send to backend for STT
    processRecordedAudio();
    setVisualState('thinking');
    hideNotice();
  }

  // Actually record and send to backend STT
  async function processRecordedAudio() {
    if (!state.audioContext || !state.microphone) return;

    // Get the data from analyser
    const bufferLength = state.analyser.frequencyBinCount;
    const dataArray = new Uint8Array(bufferLength);
    state.analyser.getByteTimeDomainData(dataArray);

    // Calculate if there's significant audio (voice detection)
    let sum = 0;
    for (let i = 0; i < dataArray.length; i++) {
      const val = dataArray[i] - 128;
      sum += val * val;
    }
    const rms = Math.sqrt(sum / dataArray.length);

    // Threshold for voice detection
    const voiceThreshold = 50;
    if (rms < voiceThreshold) {
      // Too quiet — nothing to transcribe
      showNotice('No speech detected');
      setVisualState('idle');
      return;
    }

    // In a full implementation, we would encode the audio and send to STT backend
    // For now, we'll use the Web Speech API on the frontend as a demo
    // But per requirements: keep STT independent and use backend when available

    // TODO: Send to backend /api/stt with recorded audio blob
    // For now, fallback to browser STT
    try {
      // This is a simplified approach — in production, encode WAV and send to /stt endpoint
      const transcript = await recognizeSpeechBrowser();
      if (transcript) {
        addMessage('user', transcript);
        setVisualState('thinking');

        // Process through core
        try {
          const response = await api('/process_message', {
            method: 'POST',
            body: { message: transcript, provider: state.provider, model: state.model },
          });

          addMessage('assistant', response.text || String(response));
          await playTTS(response.text || String(response));
        } catch (coreErr) {
          addMessage('assistant', `Core error: ${coreErr.message}`);
        }
        setVisualState('idle');
      }
    } catch (sttErr) {
      console.error('STT error:', sttErr);
      showNotice('Speech recognition failed');
      setVisualState('idle');
    }
  }

  // Browser-based speech recognition fallback. Chrome sends the recording to Google,
  // which the owner has not authorized, so it is refused before it starts.
  const BROWSER_SPEECH_AUTHORIZED = false;
  async function recognizeSpeechBrowser() {
    if (!BROWSER_SPEECH_AUTHORIZED) return null;
    return new Promise((resolve) => {
      if (!window.SpeechRecognition && !window.webkitSpeechRecognition) {
        resolve(null);
        return;
      }

      const RecognitionClass = window.SpeechRecognition || window.webkitSpeechRecognition;
      const recognition = new RecognitionClass();
      recognition.continuous = false;
      recognition.interimResults = false;
      recognition.lang = 'en-US';

      recognition.onresult = (event) => {
        const transcript = event.results[0][0].transcript;
        resolve(transcript);
      };

      recognition.onerror = (event) => {
        resolve(null);
      };

      // Listen for a short duration
      recognition.start();
      setTimeout(() => {
        recognition.stop();
        resolve(null);
      }, 5000);
    });
  }

  // -------------------------------------------------------------------------
  // UI event handlers
  // -------------------------------------------------------------------------
  micControl.addEventListener('mousedown', (e) => {
    e.preventDefault();
    isPressing = true;
    startListening();

    // Auto-stop after 5 seconds to prevent indefinite holding
    if (pressTimeout) clearTimeout(pressTimeout);
    pressTimeout = setTimeout(() => {
      if (isPressing) {
        stopListening();
        isPressing = false;
        showNotice('Time limit — release button');
      }
    }, 5000);
  });

  window.addEventListener('mouseup', () => {
    if (isPressing) {
      stopListening();
      isPressing = false;
      if (pressTimeout) clearTimeout(pressTimeout);
    }
  });

  window.addEventListener('mouseleave', () => {
    if (isPressing) {
      stopListening();
      isPressing = false;
      if (pressTimeout) clearTimeout(pressTimeout);
    }
  });

  sendButton.addEventListener('click', submitTextMessage);

  textInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      submitTextMessage();
    }
  });

  providerSelect.addEventListener('change', (e) => {
    state.provider = e.target.value;
    updateStatusDisplay();
    showNotice(`Provider set to: ${state.provider}`);
  });

  voiceSelect.addEventListener('change', (e) => {
    // Voice selection handled per TTS call
  });

  volumeRange.addEventListener('input', () => {
    volumeValue.textContent = volumeRange.value;
  });

  speedRange.addEventListener('input', () => {
    speedValue.textContent = speedRange.value;
  });

  // Settings modal
  document.getElementById('settingsBtn').addEventListener('click', () => {
    document.getElementById('settingsModal').style.display = 'flex';
  });

  document.querySelector('.modal-close').addEventListener('click', () => {
    document.getElementById('settingsModal').style.display = 'none';
  });

  document.getElementById('cancelSettings').addEventListener('click', () => {
    document.getElementById('settingsModal').style.display = 'none';
  });

  // Save settings
  document.getElementById('saveSettings').addEventListener('click', () => {
    // Apply settings from UI
    state.provider = providerSelect.value;
    showNotice(`Settings saved: provider=${state.provider}`);
    document.getElementById('settingsModal').style.display = 'none';
  });

  // Close modal on overlay click
  document.querySelector('.modal').addEventListener('click', (e) => {
    if (e.target === e.currentTarget) {
      document.getElementById('settingsModal').style.display = 'none';
    }
  });

  // -------------------------------------------------------------------------
  // Notice system
  // -------------------------------------------------------------------------
  function showNotice(text) {
    connStatusText.textContent = text;
    const notice = document.getElementById('connectionNotice');
    notice.style.display = 'block';
    setTimeout(() => {
      notice.style.display = 'none';
    }, 3000);
  }

  function hideNotice() {
    document.getElementById('connectionNotice').style.display = 'none';
  }

  // -------------------------------------------------------------------------
  // Animation loop
  // -------------------------------------------------------------------------
  let lastTime = 0;

  function animate(time) {
    const dt = (time - lastTime) / 1000;
    lastTime = time;

    // Update particles
    updateParticles(dt);

    // Draw particles
    drawParticles();

    requestAnimationFrame(animate);
  }

  // -------------------------------------------------------------------------
  // Initialize everything
  // -------------------------------------------------------------------------
  function init() {
    // Check reduced motion preference
    CONFIG.reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    if (CONFIG.reducedMotion) {
      // Skip particle system or minimize
      initParticles(); // Still init but will be minimal
    } else {
      initParticles();
    }

    // Start animation loop
    requestAnimationFrame(animate);

    // Initial status poll
    pollProviderStatus();

    // Set initial state display
    updateStatusDisplay();

    // If reduced motion, disable mouse press-to-talk auto-timer behavior
    if (CONFIG.reducedMotion) {
      // Simplify: just toggle on/off click
      let toggled = false;
      micControl.addEventListener('click', () => {
        toggled = !toggled;
        if (toggled) {
          startListening();
          setVisualState('listening');
        } else {
          stopListening();
          setVisualState('idle');
        }
      });
    }

    // Poll provider status periodically
    setInterval(pollProviderStatus, 8000);
  }

  // Sidebar toggle click
  sidebarToggle.addEventListener('click', () => {
    sidebar.classList.toggle('collapsed');
    chatMain.classList.toggle('collapsed');
    composer.classList.toggle('collapsed');
  });

  // Composer input handler — Enter sends, Shift+Enter new line
  composerInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      if (e.shiftKey) {
        // Shift+Enter inserts a newline
        const val = composerInput.value;
        composerInput.value = val + '\n';
      } else {
        submitTextMessage();
      }
    }
  });

  // Composer input — grow as user types
  composerInput.addEventListener('input', () => {
    const minHeight = 40;
    const maxHeight = 180;
    composerInput.style.height = minHeight + 'px';
    composerInput.style.height = Math.min(
      maxHeight,
      minHeight + composerInput.scrollHeight
    ) + 'px';
  });

  // Start when DOM is ready
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentocomplete', init);
  } else {
    init();
  }

})();
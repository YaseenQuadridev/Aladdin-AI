"""The program that turns speech into text and text into speech, on this computer.

Aladdin's own Python runs in translation on this ARM laptop, so the models run here, in a
Python of their own that uses the processor directly. ``speech.py`` starts this file and talks
to it through its input and output. It opens no network connection and writes no file.

A request is one letter (L: listen, S: say), a length and the data. A reply is o (done) or
e (did not work), a length and the data. It ends when Aladdin closes the input.
"""

import io
import os
import struct
import sys
import wave

THREADS = 6
HEAD = struct.Struct(">cI")


def load(folder, voice):
    import numpy
    import sherpa_onnx

    listen, speak = os.path.join(folder, "listen"), os.path.join(folder, "speak")
    recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=os.path.join(listen, "encoder.int8.onnx"),
        decoder=os.path.join(listen, "decoder.int8.onnx"),
        joiner=os.path.join(listen, "joiner.int8.onnx"),
        tokens=os.path.join(listen, "tokens.txt"),
        num_threads=THREADS,
        model_type="nemo_transducer",
    )
    parts = sherpa_onnx.OfflineTtsSupertonicModelConfig(
        duration_predictor=os.path.join(speak, "duration_predictor.int8.onnx"),
        text_encoder=os.path.join(speak, "text_encoder.int8.onnx"),
        vector_estimator=os.path.join(speak, "vector_estimator.int8.onnx"),
        vocoder=os.path.join(speak, "vocoder.int8.onnx"),
        tts_json=os.path.join(speak, "tts.json"),
        unicode_indexer=os.path.join(speak, "unicode_indexer.bin"),
        voice_style=os.path.join(speak, "voice.bin"),
    )
    config = sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(supertonic=parts, num_threads=THREADS)
    )
    speaker = sherpa_onnx.OfflineTts(config)
    if not 0 <= voice < speaker.num_speakers:
        raise ValueError("no such voice")
    style = sherpa_onnx.GenerationConfig()
    style.sid = voice
    style.extra = {"lang": "en"}

    def to_text(data):
        with wave.open(io.BytesIO(data)) as file:
            rate, raw = file.getframerate(), file.readframes(file.getnframes())
        stream = recognizer.create_stream()
        stream.accept_waveform(rate, numpy.frombuffer(raw, "<i2").astype("float32") / 32768)
        recognizer.decode_stream(stream)
        return stream.result.text.strip().encode("utf-8")

    def to_sound(data):
        made = speaker.generate(data.decode("utf-8"), style)
        samples = numpy.clip(numpy.asarray(made.samples) * 32767, -32768, 32767).astype("<i2")
        memory = io.BytesIO()
        with wave.open(memory, "wb") as file:
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(made.sample_rate)
            file.writeframes(samples.tobytes())
        return memory.getvalue()

    return {b"L": to_text, b"S": to_sound}


def serve(read, write, work):
    """Answer requests until the input ends."""
    while len(head := read(HEAD.size)) == HEAD.size:
        kind, length = HEAD.unpack(head)
        data = read(length)
        if len(data) != length:
            return
        try:
            state, answer = b"o", work[kind](data)
        except Exception as error:  # the next request may still work
            state, answer = b"e", type(error).__name__.encode()
        write(HEAD.pack(state, len(answer)) + answer)


def main():
    replies = os.fdopen(os.dup(1), "wb", buffering=0)
    os.dup2(2, 1)  # messages of the speech library must not get between the replies

    def write(data):
        view = memoryview(data)
        while view:
            view = view[replies.write(view):]

    try:
        work = load(sys.argv[1], int(sys.argv[2]))
    except Exception as error:
        text = type(error).__name__.encode()
        write(HEAD.pack(b"e", len(text)) + text)
        return 1
    write(HEAD.pack(b"o", 0))
    serve(sys.stdin.buffer.read, write, work)
    return 0


if __name__ == "__main__":
    sys.exit(main())

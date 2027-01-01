# Performance record

Checked on 2026-12-31 on the owner's laptop: Snapdragon X X126100 with 8 cores, 16 GB memory, plugged in, Ollama 0.21.0 with `qwen3:1.7b`. "Old" is commit ead7dee. "New" is the final code of this branch. Both ran the same script, `benchmarks/measure.py`, with the owner's settings and made-up questions.

## Result

| What | Old | New | Gain |
|---|---|---|---|
| Six chat questions, from a cold start | 61.7 s | 10.0 s | 6.2 times faster |
| The first words of the first answer, after Aladdin got ready in the background | 25.2 s | 0.39 s | 65 times faster |
| One `/task` with three agents | 105 s | 24.3 s | 4.3 times faster |
| Memory used by the model | 6,147 MB | 2,352 MB | 2.6 times less |
| Processor time for the six questions, all cores added | 242 s | 70 s | 3.5 times less |
| One safety log entry with 10,000 entries in the log | 40.6 ms | 0.27 ms | 150 times faster |
| One safety log entry in an empty log | 4.59 ms | 0.25 ms | 18 times faster |
| Loading Aladdin's code | 0.46 s | 0.43 s | About the same |
| Aladdin's own memory | 58 MB | 59 MB | The same |
| Graphics memory | 0 MB | 0 MB | Ollama does not use this graphics chip |

Chat was measured twice for each version, and tasks three times. The table shows the average, and the new numbers come from commit f29dba4, the last one with code changes. One earlier new task took 77.8 s, because the reviewer asked for corrections and 11 model calls were needed instead of 6.

## What was slow, and what changed

1. **Memory.** Ollama reserved room for 40,960 tokens, over 6 GB. Aladdin now asks for 8,192, which is about 25,000 letters of English together with the answer. In a longer conversation the oldest turns are left out, and Aladdin says so. A single text that cannot fit is refused with a message.
2. **Hidden thinking.** The model wrote hundreds of hidden words before each answer. For one night it did this only for questions with numbers and for the reviewer. It now always does it again, see "Thinking is on again".
3. **Processor.** Ollama used 4 of the 8 cores. With 8 it writes 36.9 tokens in a second instead of 27.3, and reads 109 instead of 58.
4. **Repeated work.** A slow answer was thrown away after 30 seconds and started again, up to three times. It is now started once and may take longer.
5. **Smaller requests.** The rules were sent twice, and six tools that are turned off were offered every time.
6. **Waiting.** Answers appear word by word. The model loads while the first question is typed. A cancelled answer stops using the processor.
7. **Safety log.** The whole log was read again for every entry. It is now read again only if something else changed it.

## Answer quality

Turning the hidden thinking off has a price, so it was measured with 20 questions that have one right answer. Without thinking they were asked three times, with thinking once.

| Questions | With thinking | Without thinking |
|---|---|---|
| 10 plain questions | 10 of 10, 4.4 s each | 28 of 30, 0.4 s each |
| 10 questions with numbers or logic | 10 of 10, 5.4 s each | 24 of 30, 0.6 s each |

Without thinking, the reviewer also accepted one wrong draft of four, and with thinking none. That is why numbers and the reviewer kept it.

In the chat test, all answers were right from a cold start. In one of the two runs with a loaded model, the answer about the blue sky left out the expected word "scatter".

A sum written in words, such as "seven times eight", got no thinking at first. A reviewer got the answer 24 once. In a new test it was wrong once in 4 tries without thinking, and never in 4 with thinking. Words such as "times", "plus" and "half" now also turn thinking on, which takes about 2 seconds instead of 0.3. A sum without any of these words can still be missed.

Some models cannot think first. Aladdin then asks once more without thinking, and remembers it.

## Thinking is on again

On 2026-12-31 the owner chose right answers over fast ones, so Aladdin now thinks before every answer. The other speed changes stay. This was measured through Aladdin itself, each question in a new conversation.

| | Thinking only for numbers | Always thinking |
|---|---|---|
| Six chat questions, model loaded | 10.0 s | 28.8 s, 6 of 6 right |
| 20 questions with one right answer | not measured this way | 40 of 40 in two rounds, 8 s each, slowest 23 s |
| "Seven times eight" | a reviewer once got 24 | 4 of 4 right, 4 s each |
| A task with three agents | 24.3 s | 69 s and 88 s |

The model is small, so it can still be wrong. To make it fast again, set `providers.primary.thinking: false` in `config.yaml`, or leave the value empty to think only for numbers.

## Why not 100 times faster

Aladdin itself is not what takes the time. One message costs 0.40 ms in Aladdin's own code, and the average answer takes more than a second in the model. If that code took no time at all, for example in Rust or C++, an answer would be less than 0.1 percent faster.

The model writes 37 tokens in a second on this processor. A short poem of 20 tokens therefore needs half a second. The old average was 10.3 s for each answer in the chat test, so 100 times faster means 0.1 s, which is time for only 4 tokens. This processor cannot write a normal answer in that time with this model.

Only the safety log became more than 100 times faster, and only with a long log.

## What could still help

- The laptop's AI chip (NPU). It was measured, see the next part.
- A smaller model, which would be faster and make more mistakes.
- An online model, which would be faster and better, but would receive what is typed. The owner decides that for each service.

## The AI chip

The owner allowed a look at the AI chip. GenieX 0.4.0 and the models were already on the laptop, so nothing was installed or downloaded. Both sides got the same questions, without thinking, one after the other on a quiet laptop.

| | Processor, Qwen3 1.7B | AI chip, Qwen3 1.7B | AI chip, Qwen3 4B |
|---|---|---|---|
| Words written in a second | 45.7 | 29.5 | 13.7 |
| Reading a text of about 950 tokens | 8.8 s | 0.5 s | 1.0 s |
| Sums right | 8 of 10 | 8 of 10 | 6 of 10 |
| Facts right | 10 of 10 | 9 of 10 | 10 of 10 |
| Processor time for the whole test | 158 s | 39 s | 34 s |

The chip reads much faster and leaves the processor mostly free. It writes slower, and its answers are not better. These chip models hold 4,096 tokens, half of what Aladdin uses now. Loading failed while the model on the processor was also loaded, probably because memory ran out. In one try with thinking turned on, the model did not think. Aladdin therefore stays on the processor.

This was one run with few questions, so small differences mean little.

## Other languages

No code was moved to another language. No Rust compiler is installed, and the numbers above show there is nothing to gain.

## Limits of these numbers

- The questions are few and short. Long answers take longer, about one second for 37 tokens.
- Other programs change the result. The laptop was otherwise quiet, but not empty.
- The task times depend on how many corrections the reviewer asks for.

## Run it again

Use Python 3.11 from the project folder, with `PYTHONPATH` set to `src`:

```
python benchmarks/measure.py chat
python benchmarks/measure.py task
python benchmarks/measure.py log
python benchmarks/measure.py startup
python benchmarks/measure.py overhead
```

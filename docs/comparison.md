# Comparison with similar projects

OpenAI's Skydive, in the ChatGPT desktop app on macOS since 14 December 2026 and on Windows since
18 December, is closed source. [awesome-skydive-alternatives][awesome] indexes about 255 related
open-source repositories. The table shows Skydive and the most-starred projects that publish speed
or cost figures, as of 24 December 2026. Each measured on its own machines and tasks, so the
figures are rough guides only.

| Project | Stars | Platforms | Local model | Speed, as published | Cost, as published |
|---|---|---|---|---|---|
| Open Skydive | – | macOS (Apple silicon) | Yes (d1-2B) | First action 0.54 to 1.08 s after speech ends (real Mac, one take); 0.71 s median on a simulated desktop (17 December, earlier code); decision model 0.17 s per step, median (Jev 1.14); goals: three flight sites compared in 46 to 53 s, three hotel sites in 66 to 68 s (real Mac) | About US$0.0026 per command, estimated (Jev 1.14 on OpenRouter); 1 to 5 US cents per goal |
| [Skydive][skydive] (OpenAI) | Closed source | ChatGPT desktop app: macOS 26 or later, Windows | No | Mostly relative: responds 17 times (Default) or 26 times (Fastest) faster than ChatGPT's earlier computer use; about 2 min per OSWorld 2.1 task, against 11 | In ChatGPT Pro, from US$100 a month (not in the EEA, UK or Switzerland), and in Business Premium seats (US$100 a month billed annually, US$125 monthly); Plus users can try it free, up to 60 minutes a week, during a holiday promotion |
| [Freefall][freefall] | 42,860 | macOS 14+ (Apple silicon); Windows and Linux in preview | Yes (Ollama, LM Studio, vLLM) | 1.2 s to first token (Gemini 3.1 Flash Lite), plus about 0.4 s for a safety check before a click; on a simulated app with the model's time as a fixed stand-in, 1.23 s (typing) to 1.68 s (clicking) from releasing the talk keys, 2.06 to 2.45 s hands-free | US$0.0012 to 0.0023 per test task (estimate, in [BENCHMARKS.md][ff-bench]) |
| [Opensky][opensky] | 8,215 | macOS (Apple silicon), Windows, Linux | Yes (Qwen3-VL 2B) | 1.16 to 1.31 s from the end of the audio clip to an action handed to a simulated desktop (Gemini Live); 3.47 s from end of speech to the first action request (ChatGPT, Linux); a shopping task in 73 s (ChatGPT, Linux) | A ChatGPT plan, US$0 with its local model, or US$0.02 to 5.02 an hour with API keys, at 30 commands an hour (estimate, in [docs/costs.md][os-costs]) |
| [DeskDive][deskdive] | 6,162 | Linux, macOS, Windows | Yes (Ollama) | 1.36 s to first token (DeepSeek, Linux); local decision models 0.01 to 0.17 s (RTX 4090) | US$0 with local models; not published for API models |
| [Valen-Team/open-skydive][valen] | 718 | macOS (Apple silicon), Windows, Linux; desktop control on macOS and Windows is experimental | Yes (Ollama, LM Studio) | 0.88 s from end of speech to a click for one command, and with several in a sentence the first click lands before you finish (Linux); 0.33 to 0.52 s from screenshot to proposed action (DeepSeek); 0.10 to 0.23 s per decision (Valen 4B, its decision model); three checked results 1.23 to 1.69 s after speech ends | Not published |
| [localdive][localdive] | 655 | macOS, Windows, Linux | Only local (Ollama) | Not published for Macs | US$0 (local) |
| [iCode Dive][icode] | 607 | Windows, Linux, macOS | No | 5.2 to 6.1 s for a one-click test task, whole turn, median (Qwen Omni, Gemini Live) | Not published |
| [airglide][airglide] | 342 | macOS 14+ (Apple silicon), Windows 10 and 11 | Yes (a text-only server you run) | 2.8 s per step, median (gpt-6-luna; 2.2 s at low effort) | Not published; about 2,100 tokens in (mostly cached) and 150 to 200 out per step |

## Cost per command

The projects count cost per command, test task, step, hour or month. Where the figures allow, the
table turns them into one spoken command.

| Setup | Per command | How |
|---|---|---|
| Open Skydive, Jev 1.14 on OpenRouter | About US$0.0026 (estimate) | The demo's seven commands, replayed offline, average US$0.0019; real screens hold more text ([how](how-it-works.md#on-a-real-mac)) |
| Open Skydive, Jev 1.14, offline tests | About US$0.0009 on average | A run of the 345 test commands on rendered screens costs US$0.32 (18 December 2026); 2.3 requests a command, against 4.4 for the demo's seven |
| Opensky, DeepSeek V4.1 Flash | About US$0.0008 off-peak, 0.0017 at peak | Its hourly estimate ÷ its 30 commands an hour, each one action and a check |
| Freefall | US$0.0012 to 0.0023 per test task | Its own estimate for three planner models on ten test tasks, which it doesn't describe; the method isn't published |
| airglide, gpt-6-luna | About US$0.0001 to 0.0004 per step; steps per command not published | Its tokens per step at OpenAI's list prices, not counting reasoning tokens, if any |
| Opensky, realtime and live models | About US$0.007 (OpenAI Realtime mini) to 0.17 (Gemini Live, sharing the screen all hour; 0.03 when shared for 20 s per request) | Its hourly estimates ÷ 30 commands of one action and a check |
| Opensky, Gemini 4 Neon | About US$0.018 (OpenRouter) to 0.031 (Vercel) | Its hourly estimates ÷ 30 commands of one action and a check |
| Skydive | About US$0.15 at Default, 1.4 at Fastest | A plan's monthly fee ÷ its Skydive hours a month (5 a week on Pro 100 at US$100; 2.7 a week at Fastest, only on Pro 500, taken as US$500), at 30 commands an hour, if the whole fee pays for Skydive |
| Local models (Freefall, Opensky, DeskDive, localdive, Valen, airglide) | US$0 | Hardware and power not counted |

Open Skydive costs less per command than realtime speech models at paid rates or Gemini 4 Neon,
and than Skydive unless you already pay for ChatGPT Pro or Business Premium, or for Plus during
its holiday promotion (up to 60 minutes a week until 2 January 2027). Against the cheapest cloud
setups the units differ: on rendered test screens Open Skydive averages US$0.0009 over its 345
offline test commands and US$0.0019 over the demo's longer ones, close to Opensky with DeepSeek
(US$0.0008 off-peak, 0.0017 at peak, for a command with one action and a check) and Freefall
(US$0.0012 to 0.0023 a test task, whose tasks aren't described). Its real-Mac estimate, about
US$0.0026, is above both, and airglide may cost less. With a cheaper decision model a test run
costs less, but fewer tests pass ([Decision models][models]). Local models cost nothing.

## Speed

No two projects time the same span. From the end of speech to the first action:

- Open Skydive: 0.54 to 1.08 s on a real Mac (six commands in one take), the longest when it asks the
  model again first, as for two commands in a sentence or to see the screen; 0.71 s median on a
  simulated desktop (17 December, earlier code). It waits for 0.5 s of silence.
- Valen-Team/open-skydive: 0.88 s to a click for one command (Linux). With several in a sentence,
  its first click lands before you finish talking.
- Opensky: 1.16 to 1.31 s from the end of the audio clip to an action handed to a simulated
  desktop (Gemini Live); timing from the clip's end favours it by up to about 0.2 s.
- Freefall: 2.06 to 2.45 s hands-free, on a simulated app with the model's time as a stand-in.
- Skydive publishes no seconds; it often starts before you finish talking.

Per step, Open Skydive's decision model takes 0.19 s (median, Jev 1.14, with the network). Decision
models are as fast elsewhere (Valen 4B 0.10 to 0.23 s, DeskDive's local ones 0.01 to 0.17 s), and
Freefall and Valen can use Jev too; general-purpose models take 0.33 to 2.8 s.

Whole tasks, each project's own: Open Skydive compares three flight sites in 46 to 53 s and three hotel
sites in 66 to 68 s. Opensky finds a camera in a shop, checks a review and puts it into the cart in 73 s
(ChatGPT, Linux). Skydive takes about 2 min per OSWorld 2.1 task. The tasks differ, so this is no ranking.

## Sources

Checked on 24 December 2026 (Skydive's own pages on 18 December); several of these pages change often.

- Skydive: [announcement][skydive], [help][sk-help], [rate card][sk-rate],
  [ChatGPT pricing][sk-price], [business pricing][sk-biz]
- Freefall: [README][freefall], [BENCHMARKS.md][ff-bench] (15 December 2026)
- Opensky: [README][opensky], [docs/costs.md][os-costs] (prices of 15 December 2026),
  [docs/latency.md][os-lat]
- DeskDive: [README][deskdive], [docs/benchmarks.md][dd-bench] (v0.4.0)
- iCode Dive: [README][icode], results with [Gemini Live][ic-gemini] and [Qwen][ic-qwen]
- localdive: [README][localdive], [docs/models.md][ld-models]
- Valen-Team/open-skydive: [README][valen], [models and privacy][va-models],
  [docs/performance.md][va-perf]
- airglide: [README][airglide], [gpt-6-luna prices][luna]
- Open Skydive: [How it works](how-it-works.md#on-a-real-mac)

[Back to the README](../README.md)

[models]: ../README.md#decision-models
[awesome]: https://github.com/manuelpaulo/awesome-skydive-alternatives
[skydive]: https://openai.com/index/meet-skydive/
[sk-help]: https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac
[sk-rate]: https://help.openai.com/en/articles/12642688-chatgpt-rate-card-plus-and-pro-plans
[sk-price]: https://chatgpt.com/pricing
[sk-biz]: https://openai.com/business/pricing
[freefall]: https://github.com/walidboulanouar/freefall
[ff-bench]: https://github.com/walidboulanouar/freefall/blob/main/BENCHMARKS.md
[opensky]: https://github.com/saadkamal/opensky
[os-costs]: https://github.com/saadkamal/opensky/blob/main/docs/costs.md
[os-lat]: https://github.com/saadkamal/opensky/blob/main/docs/latency.md
[deskdive]: https://github.com/lymvista/DeskDive
[dd-bench]: https://github.com/lymvista/DeskDive/blob/main/docs/benchmarks.md
[icode]: https://github.com/icodehq/icode-dive
[ic-gemini]: https://github.com/icodehq/icode-dive/blob/master/docs/evaluation/results/2026-12-18-gemini-live.md
[ic-qwen]: https://github.com/icodehq/icode-dive/blob/master/docs/evaluation/results/2026-12-17-qwen.md
[localdive]: https://github.com/EschatiaLabs/localdive
[ld-models]: https://github.com/EschatiaLabs/localdive/blob/main/docs/models.md
[valen]: https://github.com/Valen-Team/open-skydive
[va-models]: https://valen-team.github.io/open-skydive/start/models-and-privacy/
[va-perf]: https://github.com/Valen-Team/open-skydive/blob/main/docs/performance.md
[airglide]: https://github.com/castor639/airglide
[luna]: https://developers.openai.com/docs/models/gpt-6-luna

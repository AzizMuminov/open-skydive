# Comparison with similar projects

OpenAI's Skydive, in the ChatGPT desktop app since 14 December 2026, is closed source.
[awesome-skydive-alternatives](https://github.com/manuelpaulo/awesome-skydive-alternatives)
indexes about 255 related open-source repositories. The table shows the most-starred projects that
publish speed or cost figures, as of 18 December 2026. Each measured on its own machines and
tasks, so the figures are rough guides only.

| Project | Speed, as published | Cost, as published |
|---|---|---|
| Open Skydive | 0.19 s per step, median (Jev 1.14, real Mac) | About US$0.003 per command |
| [Freefall](https://github.com/walidboulanouar/freefall) | 1.2 s to first token (Gemini 3.1 Flash Lite), plus about 0.4 s for a safety check before a click | US$0.0012 to 0.0023 per test task (estimate) |
| [Opensky](https://github.com/saadkamal/opensky) | 1.2 to 1.3 s from end of speech to the first action (Gemini Live, simulated desktop); 3.5 s (ChatGPT, Linux) | A ChatGPT plan, US$0 with its local model, or US$0.02 to 3.08 an hour with API keys (estimate) |
| [DeskDive](https://github.com/lymvista/DeskDive) | 1.36 s to first token (DeepSeek, Linux); local decision models 0.01 to 0.17 s (RTX 4090) | US$0 with local models |
| [airglide](https://github.com/castor639/airglide) | 2.8 s per step, median (gpt-6-luna) | Not published |
| [iCode Dive](https://github.com/icodehq/icode-dive) | 6.1 s for a one-click test task, whole turn, median (Gemini Live) | Not published |
| [Valen-Team/open-skydive](https://github.com/Valen-Team/open-skydive) | 0.33 to 0.50 s per action, median (DeepSeek, Linux); 0.10 to 0.23 s per decision (its decision model) | Not published |
| [localdive](https://github.com/EschatiaLabs/localdive) | Not published for Macs | US$0 (local) |

Open Skydive's 0.19 s per step (with Jev 1.14) is shorter than the 0.33 to 3.5 s reported for
general-purpose models, but decision models are as fast elsewhere, and Freefall and Valen can use
Jev too. Open Skydive also waits for 0.5 s of silence before it acts. US$0.003 per command is more
than the cheapest cloud setups (US$0.0008 to 0.0023: Freefall, and Opensky with DeepSeek) and less
than realtime speech models (US$0.007 to 0.10 per command in Opensky's estimates). Local models
cost nothing.

[Back to the README](../README.md)

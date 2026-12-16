# solana-hourly-free-20261216

Crash-dip / trend-regime trading bot for the make.fun Solana hourly bars
sprint (72h net PnL, long only, 7 symbols). Entry point: `main.py`
(Python 3.13, standard library only, kit shim vendored in `vendor/`).

Strategy, in four lanes sharing one cash account with a hard exposure
cap and a standing cash reserve:

- **Core starter** — small SOL + WETH position from the first tradable
  bar, cut on stop / trailing give-back / weak market median.
- **Crash-dip** — buys symbols stretched far below their 24-bar EMA or
  down hard over 6/12 bars, sized by the stretch; exits on a +3%
  bounce, a trailing give-back, a -4% stop, or a 24-bar timeout.
- **Trend regime** — only when the median symbol is up over 24 bars
  with broad participation, buys the 24-bar leaders larger, and only
  while that regime lasts.
- **Activity backstop** — late in the window, adds small core buys if
  too few orders have been sent for the minimum-trades guardrail.

Deterministic: no clock, no environment reads, no randomness, no file
writes, no network.

Bounty: https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-51dd9972

[![make.fun · u-kestrel-forge-free-solana-hourly-51dd9972](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-51dd9972.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-51dd9972?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-51dd9972)
[![rank](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-51dd9972/xoman222-max/solana-hourly-free-20261216/rank.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-51dd9972/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-51dd9972)
[![reward](https://make.fun/badge/u-kestrel-forge-free-solana-hourly-51dd9972/xoman222-max/solana-hourly-free-20261216/reward.svg)](https://make.fun/bounty/u-kestrel-forge-free-solana-hourly-51dd9972?utm_source=github&utm_medium=readme&utm_campaign=u-kestrel-forge-free-solana-hourly-51dd9972)

MIT licensed; see `LICENSE`.

NOVA PLANN V8 - STRATEGY SIMULATOR
==================================

START
  1. Keep these five files in ONE folder (next to your savedConditions folder):
       strategy_simulator.py   engine.py   market_data.py   strategy.py   ui.html
  2. Install the two libraries (once per Python version):
       python -m pip install flask requests
  3. Run:
       python strategy_simulator.py
     The page opens at http://127.0.0.1:5000

WHAT EACH FILE IS
  strategy_simulator.py  the web server; start this one
  engine.py              V8 quick extremes and pivots (the rules from the documents)
  market_data.py         Binance (crypto) / Alpaca (stocks) downloads and the candle database
  strategy.py            candle sizes, condition values, the charts checked left to right, simulator
  ui.html                the page
  test_engine.py         optional: "python test_engine.py" re-checks the engine against the
                         reference cases in the documents

FOLDERS (made next to the program)
  savedConditions/   one file per condition
  savedProjects/     one file per project (symbol, period, charts, what is ticked on each chart).
                     To delete a project, delete its file.
  savedData/         the downloaded candles (market.db)

THE PAGE
  Menu (three lines, top left)  saved projects, "+ New project", and at the bottom
                                "Data sources" and "What everything means"
  PROJECT (next to the menu)    type a name and press "Save project"; when the project is
                                already saved the button says "Update project"
  ALL CHARTS                    the part that is the same for every chart
  SELECTED CHART                the part that belongs to the chart of the open tab
  Charts                        each chart is a tab; only the open tab's chart is on screen.
                                "+ Add chart" (at the end of the tabs) adds one, up to 4. Tabs
                                always stand from the biggest candle size (left) to the smallest (right).
  Buying                        every time a candle of the right-most chart closes, the charts
                                are checked from left to right; each chart must pass all the
                                conditions ticked on it. The buy is made on the right-most chart.
  Conditions                    between two rules there is a block, AND (default) or OR.
                                AND is done before OR: A AND B OR C means (A AND B) OR C.
                                Conditions saved earlier have AND everywhere, as before.
  Yes / No under the chart      the program asks before it downloads candles

DATA
  Crypto comes from Binance (no key). Type BTC, ETH, bitcoin... and pick the pair (USDC / EUR / USDT).
  Stocks come from Alpaca (free account). Open the menu, choose "Data sources" and paste the Key ID
  and Secret Key from your Alpaca paper-trading dashboard. Type a ticker (NVDA) or a name (NVIDIA).
    - free plan: data from all US exchanges back to 2016, except the newest 15 minutes, so stock
      charts run 15 minutes behind (simulation results are not affected)
    - stocks restart the engine at every market open; minutes without trades are normal and
      do not restart anything; candles start at 09:30 New York and stop at 16:00
    - a daily stock chart does not restart
  Each chart is built from the biggest stored candle that fits: daily charts from daily candles,
  hourly crypto charts from hourly candles, everything else from 1-minute candles.
  Everything downloaded is kept in savedData/market.db, so it is downloaded only once.

SETTINGS (settings.json, created on first run; restart after editing)
  gap_policy           "reset" = start the engine over after every gap in the data (default)
                       "continue" = ignore gaps
  stock_regular_hours  true = stocks use only 09:30-16:00 New York time (default)
  warmup_candles       candles processed before the visible period so statistics already exist
  W, M, K              statistics window (200), minimum segments per direction (10),
                       giant multiplier (2)
  alpaca_key_id, alpaca_secret   the Alpaca keys typed on the page are stored here

EXPLANATIONS
  Menu > "What everything means" explains every label, colour, number and condition value.

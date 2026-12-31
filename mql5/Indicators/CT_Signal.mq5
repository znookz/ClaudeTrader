//+------------------------------------------------------------------+
//| CT_Signal.mq5 - BUY / SELL signals with SL, TP1-3 and results    |
//| Signal: RSI closes above the upper level = BUY, below the lower  |
//| level = SELL, with optional volume, MACD and Heikin Ashi filters.|
//| Only closed bars are used and a signal never moves (no repaint). |
//| A signal ends at TP3, at its original SL or by the exit rule of  |
//| signal_bot: after TP2 a pullback to TP1 closes it, near TP3 a    |
//| pullback to TP2 does. Up to InpMaxOpen signals of any side can   |
//| be open together (#1 to #4); a new one is skipped while all      |
//| numbers are in use. With InpOppZone a signal against an open one |
//| also needs a price between its TP1 and TP2 (off by default).     |
//| A signal of the same side waits until every open one of that     |
//| side has reached TP2.                                            |
//| On the timeframe of signal_bot only signals whose order the bot  |
//| still holds stay open: the others give their number back.        |
//| The SL line of the box is the SL of that order and moves with it.|
//| signal_bot/engine.py repeats this rule: change both together.    |
//| Entry = open of the next bar, spread included, slippage not.     |
//| SL and TP inside the same bar count as SL. The bar that reaches  |
//| TP2 (or comes near TP3) ends a signal only if it also closes     |
//| back beyond the exit price.                                      |
//| With two or more open signals the buttons above the panel show   |
//| all of them or only one (its box and marks).                     |
//| Display only, it never sends orders. The panel describes the     |
//| past, without slippage and without the bot's closing times.      |
//+------------------------------------------------------------------+
#property indicator_chart_window
#property indicator_buffers 2
#property indicator_plots   2

#property indicator_label1  "BUY"
#property indicator_type1   DRAW_ARROW
#property indicator_color1  clrLime
#property indicator_width1  2

#property indicator_label2  "SELL"
#property indicator_type2   DRAW_ARROW
#property indicator_color2  clrRed
#property indicator_width2  2

#include <Canvas\Canvas.mqh>

input group "RSI signal"
input int    InpRsiPeriod = 12;     // RSI period
input double InpRsiUpper  = 65;     // BUY when RSI closes above
input double InpRsiLower  = 35;     // SELL when RSI closes below
input group "Volume filter"
input bool   InpUseVolume = true;   // Use volume filter
input double InpVolLevel  = 1.0;    // Volume above average x
input int    InpVolBars   = 10;     // Bars in the average
input group "MACD filter"
input bool   InpUseMacd   = false;  // Use MACD filter
input int    InpMacdFast  = 12;     // Fast period
input int    InpMacdSlow  = 26;     // Slow period
input int    InpMacdSig   = 9;      // Signal period
input group "Heikin Ashi filter"
input bool   InpUseHA     = false;  // Use Heikin Ashi filter
input int    InpHaBars    = 3;      // Bars of the same colour
input double InpHaShadow  = 0.1;    // Largest opposite shadow / range
input group "SL / TP (price distance, gold = USD)"
input double InpSL        = 10.0;   // SL
input double InpTP1       = 5.0;    // TP1
input double InpTP2       = 10.0;   // TP2
input double InpTP3       = 20.0;   // TP3
input group "Exit rule after TP2 (same as [exits] in config/signal_bot.toml)"
input bool   InpExitRule  = true;   // Close on a pullback after TP2
input double InpNearTP3   = 17.5;   // Near TP3: from here a pullback to TP2 closes
input group "Open signals"
input int    InpMaxOpen   = 4;      // Signals open at the same time (1-4)
input bool   InpOppZone   = false;  // Opposite side only between TP1 and TP2 of the open ones
input bool   InpSameAfterTP2 = true; // Same side only after the open ones reach TP2
input long   InpBotMagic  = 20261228;            // Follow the orders of signal_bot (0 = no)
input ENUM_TIMEFRAMES InpBotPeriod = PERIOD_M1;  // Timeframe of the bot
input group "Display"
input int    InpStatBars  = 50000;  // Bars in the statistics (0 = all)
input int    InpMarks     = 15;     // Trades with TP / SL marks
input bool   InpShowPanel = true;   // Show statistics panel
input bool   InpFitBox    = true;   // Scale the chart to show SL, TP3 and the tags
input double InpMargin    = 25.0;   // Empty space at the right edge, % (grows for the tags)
input bool   InpAlert     = true;   // Popup alert on a new signal

#define PREFIX  "CT_Signal_"
#define PANEL_W 500
#define PANEL_H 187
#define BTN_W   96
#define BTN_H   24
#define TAG_W   84
#define TAG_H   32
#define WARMUP  300
#define SLOTS   4

struct Trade
  {
   int               side;          // 1 = buy, -1 = sell
   int               number;        // #1 to #4, the lowest free one
   datetime          signal_time;   // closed bar that gave the signal
   double            signal_price;  // its low (buy) or high (sell)
   datetime          opened;
   double            entry, sl, cost;
   double            stop;          // SL line of the box: the SL the order has at the broker now
   double            tp[3];
   int               hits;          // targets reached
   datetime          hit_time[3];
   int               stage;         // 1 = TP2 reached, 2 = near TP3 reached
   bool              active;
   int               end;           // row of the panel: 0 = TP3, 1 = back to TP2, 2 = back to TP1, 3 = SL, -1 = none yet
   double            out;           // price at the end
   bool              dropped;       // the bot holds no order for it: no result, not in the statistics
   datetime          closed;
  };

double   BuyBuffer[], SellBuffer[];
Trade    trades[];
int      n_trades, done, stats_from;
datetime stats_start;
int      open_id[SLOTS];        // open trade with number k + 1, -1 = none
int      boxed[SLOTS], n_boxed; // trades drawn with a box, newest first
datetime picked;                // opening time of the only open trade to show, 0 = all
int      box_scale;             // chart zoom the boxes were placed for
datetime box_right;
datetime alerted;               // newest bar already handled by the alert
double   fit_top, fit_bottom;
double   margin;                // right margin set last, in %
// running indicator values, updated once per closed bar
double   avg_up, avg_down, rsi, rsi_prev;
double   ema_fast, ema_slow, ema_sig;
double   ha_open, ha_close;
int      ha_up, ha_down;
CCanvas  panel, tags[5 * SLOTS];

color    ClrSL = C'239,68,68', ClrEntry = C'14,165,233', ClrBuy = C'34,197,94', ClrSell = C'244,63,94';
color    ClrTP[3] = {C'16,185,129', C'59,130,246', C'217,119,6'};

int OnInit()
  {
   if(InpRsiPeriod < 1 || InpRsiLower >= InpRsiUpper || InpVolBars < 1 || InpHaBars < 1 ||
      InpMacdFast < 1 || InpMacdSlow <= InpMacdFast || InpMacdSig < 1 ||
      InpMaxOpen < 1 || InpMaxOpen > SLOTS || InpMargin < 10 || InpMargin > 50 || InpSL <= 0 || InpTP1 <= 0 || InpTP2 <= InpTP1 || InpTP3 <= InpTP2 ||
      (InpExitRule && (InpNearTP3 <= InpTP2 || InpNearTP3 >= InpTP3)))
      return(INIT_PARAMETERS_INCORRECT);

   SetIndexBuffer(0, BuyBuffer, INDICATOR_DATA);
   SetIndexBuffer(1, SellBuffer, INDICATOR_DATA);
   PlotIndexSetInteger(0, PLOT_ARROW, 233);
   PlotIndexSetInteger(1, PLOT_ARROW, 234);
   PlotIndexSetInteger(0, PLOT_ARROW_SHIFT, 26);
   PlotIndexSetInteger(1, PLOT_ARROW_SHIFT, -26);
   PlotIndexSetDouble(0, PLOT_EMPTY_VALUE, EMPTY_VALUE);
   PlotIndexSetDouble(1, PLOT_EMPTY_VALUE, EMPTY_VALUE);
   IndicatorSetString(INDICATOR_SHORTNAME, "CT Signal");
   done = -1;
   n_trades = n_boxed = 0;
   ArrayInitialize(open_id, -1);
   fit_top = fit_bottom = 0.0;
   margin = 0.0;
   alerted = 0;
   picked = 0;
   return(INIT_SUCCEEDED);
  }

void OnDeinit(const int reason)
  {
   panel.Destroy();
   for(int k = 0; k < 5 * SLOTS; k++)
      tags[k].Destroy();
   ObjectsDeleteAll(0, PREFIX);
   if(InpFitBox)
      ChartSetInteger(0, CHART_SCALEFIX, false);
   if(reason == REASON_REMOVE)
      MakeRoom(0);
   ChartRedraw();
  }

//--- MT5 scales the chart to the bars only, so the box could be cut off
void FitScale()
  {
   if(!InpFitBox)
      return;
   int first = (int)ChartGetInteger(0, CHART_FIRST_VISIBLE_BAR);
   int start = (int)MathMax(0, first - ChartGetInteger(0, CHART_WIDTH_IN_BARS) + 1);
   int hi = iHighest(_Symbol, _Period, MODE_HIGH, first - start + 1, start);
   int lo = iLowest(_Symbol, _Period, MODE_LOW, first - start + 1, start);
   if(hi < 0 || lo < 0)
      return;
   double top = iHigh(_Symbol, _Period, hi), bottom = iLow(_Symbol, _Period, lo);
   for(int k = 0; k < n_boxed; k++)
     {
      Trade t = trades[boxed[k]];
      if(t.opened <= iTime(_Symbol, _Period, start) && box_right >= iTime(_Symbol, _Period, first))
        {
         top = MathMax(top, MathMax(t.entry, MathMax(t.stop, t.tp[2])));
         bottom = MathMin(bottom, MathMin(t.entry, MathMin(t.stop, t.tp[2])));
        }
     }
   double pad = 0.06 * (top - bottom);
   top += pad;
   bottom -= pad;
   if(top <= bottom || (top == fit_top && bottom == fit_bottom))
      return;                                             // nothing new: keep a scale set by hand
   fit_top = top;
   fit_bottom = bottom;
   ChartSetInteger(0, CHART_SCALEFIX, true);
   ChartSetDouble(0, CHART_FIXED_MAX, top);
   ChartSetDouble(0, CHART_FIXED_MIN, bottom);
   ChartRedraw();
  }

void OnChartEvent(const int id, const long &lparam, const double &dparam, const string &sparam)
  {
   string button = PREFIX + "btn";
   if(id == CHARTEVENT_OBJECT_CLICK && StringFind(sparam, button) == 0)
     {
      int number = (int)StringToInteger(StringSubstr(sparam, StringLen(button)));
      int k = (number > 0) ? open_id[number - 1] : -1;
      picked = (k < 0 || trades[k].opened == picked) ? 0 : trades[k].opened;   // the same button again = all
      DrawTrades(iTime(_Symbol, _Period, 0));
      FitScale();
      ChartRedraw();
      return;
     }
   if(id != CHARTEVENT_CHART_CHANGE)
      return;
   if(n_trades > 0 && (int)ChartGetInteger(0, CHART_SCALE) != box_scale)
      DrawTrades(iTime(_Symbol, _Period, 0));             // the tags need another distance after a zoom
   FitScale();
  }

//--- one closed bar: RSI (Wilder), MACD, Heikin Ashi
void UpdateValues(const int i, const double &open[], const double &high[], const double &low[], const double &close[])
  {
   double ha_c = (open[i] + high[i] + low[i] + close[i]) / 4.0;
   if(i == 0)
     {
      avg_up = avg_down = 0.0;
      rsi = rsi_prev = 50.0;
      ema_fast = ema_slow = close[0];
      ema_sig = 0.0;
      ha_open = (open[0] + close[0]) / 2.0;
      ha_close = ha_c;
      ha_up = ha_down = 0;
      return;
     }

   double change = close[i] - close[i - 1];
   avg_up   += (MathMax(change, 0.0) - avg_up) / InpRsiPeriod;
   avg_down += (MathMax(-change, 0.0) - avg_down) / InpRsiPeriod;
   rsi_prev = rsi;
   rsi = (avg_up + avg_down > 0.0) ? 100.0 * avg_up / (avg_up + avg_down) : 50.0;

   ema_fast += (close[i] - ema_fast) * 2.0 / (InpMacdFast + 1);
   ema_slow += (close[i] - ema_slow) * 2.0 / (InpMacdSlow + 1);
   ema_sig  += (ema_fast - ema_slow - ema_sig) * 2.0 / (InpMacdSig + 1);

   ha_open = (ha_open + ha_close) / 2.0;
   ha_close = ha_c;
   double hi = MathMax(high[i], MathMax(ha_open, ha_close));
   double lo = MathMin(low[i], MathMin(ha_open, ha_close));
   double limit = InpHaShadow * (hi - lo);
   ha_up   = (ha_close > ha_open && ha_open - lo <= limit) ? ha_up + 1 : 0;
   ha_down = (ha_close < ha_open && hi - ha_open <= limit) ? ha_down + 1 : 0;
  }

int SignalAt(const int i, const long &tick_volume[])
  {
   int side = 0;
   if(rsi > InpRsiUpper && rsi_prev <= InpRsiUpper)
      side = 1;
   if(rsi < InpRsiLower && rsi_prev >= InpRsiLower)
      side = -1;
   if(side == 0)
      return(0);
   if(InpUseVolume)
     {
      double sum = 0.0;
      for(int j = i - InpVolBars; j < i; j++)
         sum += (double)tick_volume[j];
      if((double)tick_volume[i] <= InpVolLevel * sum / InpVolBars)
         return(0);
     }
   if(InpUseMacd && side * (ema_fast - ema_slow - ema_sig) <= 0.0)
      return(0);
   if(InpUseHA && (side > 0 ? ha_up : ha_down) < InpHaBars)
      return(0);
   return(side);
  }

//--- lowest free number - 1, or -1 when InpMaxOpen signals are open
int FreeSlot()
  {
   for(int k = 0; k < InpMaxOpen; k++)
      if(open_id[k] < 0)
         return(k);
   return(-1);
  }

//--- signals of both sides must not follow each other too closely; price = entry of the new one
bool OppositeOk(const int side, const double price)
  {
   if(!InpOppZone)
      return(true);
   for(int k = 0; k < SLOTS; k++)
     {
      if(open_id[k] < 0 || trades[open_id[k]].side == side)
         continue;
      double run = -side * (price - trades[open_id[k]].entry);
      if(run < InpTP1 - 1e-6 || run > InpTP2 + 1e-6)
         return(false);
     }
   return(true);
  }

//--- same side: every open signal of that side must have reached TP2
bool SameSideOk(const int side)
  {
   if(!InpSameAfterTP2)
      return(true);
   for(int k = 0; k < SLOTS; k++)
      if(open_id[k] >= 0 && trades[open_id[k]].side == side && trades[open_id[k]].hits < 2)
         return(false);
   return(true);
  }

void OpenTrade(const int slot, const int side, const datetime signal_time, const double signal_price,
               const datetime when, const double bid, const double cost)
  {
   if(ArraySize(trades) <= n_trades)
      ArrayResize(trades, n_trades + 1, 1000);
   Trade t;
   ZeroMemory(t);
   t.side = side;
   t.signal_time = signal_time;
   t.signal_price = signal_price;
   t.opened = when;
   t.cost = cost;
   t.entry = (side > 0) ? bid + cost : bid;
   t.sl = t.entry - side * InpSL;
   t.stop = t.sl;
   t.tp[0] = t.entry + side * InpTP1;
   t.tp[1] = t.entry + side * InpTP2;
   t.tp[2] = t.entry + side * InpTP3;
   t.active = true;
   t.end = -1;
   t.number = slot + 1;
   open_id[slot] = n_trades;
   trades[n_trades++] = t;
  }

void Finish(Trade &t, const datetime when, const int end, const double price)
  {
   t.active = false;
   t.closed = when;
   t.end = end;
   t.out = price;
  }

//--- bars are bid prices: a buy closes at the bid, a sell at the ask (bid + spread)
void CheckExit(Trade &t, const datetime when, const double open, const double high, const double low, const double close)
  {
   double ask   = (t.side > 0) ? 0.0 : t.cost;
   double worst = (t.side > 0) ? low : high + ask;
   double best  = (t.side > 0) ? high : low + ask;
   double level = (t.stage > 0) ? t.tp[t.stage - 1] : t.sl;
   if(t.side * (worst - level) <= 0.0)
     {
      bool gapped = (t.side * (open + ask - level) < 0.0);  // opened beyond the level: the open is the price
      Finish(t, when, 3 - t.stage, gapped ? open + ask : level);
      return;
     }
   while(t.hits < 3 && t.side * (best - t.tp[t.hits]) >= 0.0)
      t.hit_time[t.hits++] = when;
   if(t.hits == 3)
     {
      Finish(t, when, 0, t.tp[2]);
      return;
     }
   if(!InpExitRule)
      return;
   int stage = (t.side * (best - t.entry) >= InpNearTP3) ? 2 : (t.hits >= 2) ? 1 : 0;
   if(stage <= t.stage)
      return;
   t.stage = stage;
   if(t.side * (close + ask - t.tp[stage - 1]) <= 0.0)
      Finish(t, when, 3 - stage, t.tp[stage - 1]);
  }

//--- number of the selected position if it is an order of signal_bot, else 0; comment = CTS:<number>:TP3
int BotNumber()
  {
   if(PositionGetInteger(POSITION_MAGIC) != InpBotMagic || PositionGetString(POSITION_SYMBOL) != _Symbol)
      return(0);
   string part[];
   int number = (StringSplit(PositionGetString(POSITION_COMMENT), ':', part) > 1) ? (int)StringToInteger(part[1]) : 0;
   return((number < 1 || number > SLOTS) ? 0 : number);
  }

//--- the bot moves the SL inside a bar, so this runs on every tick; true = a line has to be drawn again
bool FollowStops()
  {
   if(InpBotMagic <= 0 || _Period != InpBotPeriod)
      return(false);
   bool moved = false;
   for(int p = PositionsTotal() - 1; p >= 0; p--)
     {
      int number = (PositionGetTicket(p) > 0) ? BotNumber() : 0;
      int k = (number > 0) ? open_id[number - 1] : -1;
      if(k < 0)
         continue;
      datetime at = (datetime)PositionGetInteger(POSITION_TIME);
      if(at < trades[k].opened || at >= trades[k].opened + PeriodSeconds())
         continue;                                        // number of another signal until the next bar
      double sl = PositionGetDouble(POSITION_SL);
      if(sl <= 0.0 || MathAbs(sl - trades[k].stop) < _Point / 2)
         continue;
      trades[k].stop = sl;
      moved = true;
     }
   return(moved);
  }

//--- on the bot's timeframe the open signals are the ones whose order the bot holds at the broker
void FollowBot(const int last, const datetime &time[], const double &open[], const double &high[], const double &low[],
               const double &close[], const int &spread[])
  {
   int before[SLOTS];
   ArrayCopy(before, open_id);
   ArrayInitialize(open_id, -1);
   for(int p = PositionsTotal() - 1; p >= 0; p--)
     {
      int number = (PositionGetTicket(p) > 0) ? BotNumber() : 0;
      if(number == 0 || open_id[number - 1] >= 0)
         continue;
      int side = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) ? 1 : -1;
      datetime at = (datetime)PositionGetInteger(POSITION_TIME);
      int i = last + 1;                                   // bar of the entry, the signal is the bar before it
      while(i > stats_from && time[i] > at)
         i--;
      if(i <= stats_from)
         continue;
      int k = n_trades - 1;
      while(k >= 0 && (trades[k].opened != time[i] || trades[k].side != side))
         k--;
      if(k < 0)                                           // the number limit had skipped it on this chart
        {
         k = n_trades;
         OpenTrade(number - 1, side, time[i - 1], (side > 0) ? low[i - 1] : high[i - 1], time[i], open[i], spread[i - 1] * _Point);
         if(side > 0)
            BuyBuffer[i - 1] = low[i - 1];
         else
            SellBuffer[i - 1] = high[i - 1];
         for(int j = i; j <= last && trades[k].active; j++)
            CheckExit(trades[k], time[j], open[j], high[j], low[j], close[j]);
        }
      if(!trades[k].active)                               // the bars say it ended, but the bot still holds the order
        {
         trades[k].dropped = false;
         trades[k].active = true;
         trades[k].end = -1;
        }
      trades[k].number = number;
      open_id[number - 1] = k;
     }
   for(int j = 0; j < SLOTS; j++)
     {
      int k = before[j];
      if(k < 0 || !trades[k].active || open_id[trades[k].number - 1] == k)
         continue;
      trades[k].active = false;
      trades[k].dropped = true;
     }
  }

int OnCalculate(const int rates_total,
                const int prev_calculated,
                const datetime &time[],
                const double &open[],
                const double &high[],
                const double &low[],
                const double &close[],
                const long &tick_volume[],
                const long &volume[],
                const int &spread[])
  {
   int last = rates_total - 2;                            // newest closed bar
   if(last <= WARMUP + InpVolBars)
      return(0);
   bool full = (prev_calculated <= 0 || last < done);
   if(!full && last == done)
     {
      if(FollowStops())
        {
         DrawTrades(time[rates_total - 1]);
         ChartRedraw();
        }
      FitScale();                                         // price may leave the fixed scale inside a bar
      return(rates_total);
     }
   if(full)
     {
      done = -1;
      n_trades = n_boxed = 0;
      ArrayInitialize(open_id, -1);
      stats_from = MathMax(WARMUP + InpVolBars, (InpStatBars > 0) ? last - InpStatBars : 0);
      stats_start = time[stats_from];
     }

   for(int i = done + 1; i <= last; i++)
     {
      BuyBuffer[i] = EMPTY_VALUE;
      SellBuffer[i] = EMPTY_VALUE;
      UpdateValues(i, open, high, low, close);
      if(i < stats_from)
         continue;
      for(int k = 0; k < SLOTS; k++)
        {
         if(open_id[k] < 0)
            continue;
         CheckExit(trades[open_id[k]], time[i], open[i], high[i], low[i], close[i]);
         if(!trades[open_id[k]].active)
            open_id[k] = -1;
        }
      if(i == last && InpBotMagic > 0 && _Period == InpBotPeriod)
         FollowBot(last, time, open, high, low, close, spread);
      int side = SignalAt(i, tick_volume);
      int slot = FreeSlot();
      if(side == 0 || slot < 0 || !OppositeOk(side, open[i + 1] + (side > 0 ? spread[i] * _Point : 0.0)) || !SameSideOk(side))
         continue;
      OpenTrade(slot, side, time[i], (side > 0) ? low[i] : high[i], time[i + 1], open[i + 1], spread[i] * _Point);
      if(side > 0)
         BuyBuffer[i] = low[i];
      else
         SellBuffer[i] = high[i];
     }
   done = last;
   BuyBuffer[rates_total - 1] = EMPTY_VALUE;
   SellBuffer[rates_total - 1] = EMPTY_VALUE;

   FollowStops();
   DrawTrades(time[rates_total - 1], full);
   FitScale();
   ChartRedraw();

   // not tied to `full`: MT5 recalculates everything after a reconnect, and that signal must not be lost
   datetime now = time[rates_total - 1];
   if(InpAlert && alerted > 0 && now > alerted && n_trades > 0 && trades[n_trades - 1].opened == now)
     {
      Trade t = trades[n_trades - 1];
      Alert(_Symbol, " ", StringSubstr(EnumToString(_Period), 7), " ", Named(t, (t.side > 0) ? "BUY" : "SELL"), " ",
            DoubleToString(t.entry, _Digits), "  SL ", DoubleToString(t.sl, _Digits),
            "  TP1 ", DoubleToString(t.tp[0], _Digits), "  TP2 ", DoubleToString(t.tp[1], _Digits),
            "  TP3 ", DoubleToString(t.tp[2], _Digits));
     }
   alerted = now;                                         // the bar at loading time gives no alert
   return(rates_total);
  }

void Mark(const string name, const datetime when, const double price, const string text, const color clr, const int anchor)
  {
   string obj = PREFIX + "m_" + name;
   ObjectCreate(0, obj, OBJ_TEXT, 0, when, price);
   ObjectSetString(0, obj, OBJPROP_TEXT, text);
   ObjectSetString(0, obj, OBJPROP_FONT, "Tahoma Bold");
   ObjectSetInteger(0, obj, OBJPROP_FONTSIZE, 8);
   ObjectSetInteger(0, obj, OBJPROP_COLOR, clr);
   ObjectSetInteger(0, obj, OBJPROP_ANCHOR, anchor);
   ObjectSetInteger(0, obj, OBJPROP_SELECTABLE, false);
  }

string Named(const Trade &t, const string text)
  {
   return(InpMaxOpen > 1 ? "#" + (string)t.number + " " + text : text);
  }

//--- everything on the chart, the panel last so that no line covers it; a picked trade that has ended gives the view of all trades back
void DrawTrades(const datetime now, const bool full = false)
  {
   int n_open = 0;
   bool found = false;
   for(int k = 0; k < SLOTS; k++)
      if(open_id[k] >= 0)
        {
         n_open++;
         found = found || trades[open_id[k]].opened == picked;
        }
   if(!found || n_open < 2)
      picked = 0;
   DrawMarks();
   DrawBoxes(now);
   DrawButtons(n_open);
   if(InpShowPanel)
      DrawPanel(full);
  }

void Button(const int number, const int column, const string text, const color clr, const bool on)
  {
   string obj = PREFIX + "btn" + (string)number;
   ObjectCreate(0, obj, OBJ_BUTTON, 0, 0, 0);
   ObjectSetInteger(0, obj, OBJPROP_CORNER, CORNER_LEFT_LOWER);
   ObjectSetInteger(0, obj, OBJPROP_XDISTANCE, 8 + column * (BTN_W + 5));
   ObjectSetInteger(0, obj, OBJPROP_YDISTANCE, 8 + (InpShowPanel ? PANEL_H + 6 : 0) + BTN_H);
   ObjectSetInteger(0, obj, OBJPROP_XSIZE, BTN_W);
   ObjectSetInteger(0, obj, OBJPROP_YSIZE, BTN_H);
   ObjectSetString(0, obj, OBJPROP_TEXT, text);
   ObjectSetString(0, obj, OBJPROP_FONT, "Tahoma Bold");
   ObjectSetInteger(0, obj, OBJPROP_FONTSIZE, 8);
   ObjectSetInteger(0, obj, OBJPROP_COLOR, on ? clrWhite : clr);
   ObjectSetInteger(0, obj, OBJPROP_BGCOLOR, on ? C'67,56,202' : C'30,38,56');
   ObjectSetInteger(0, obj, OBJPROP_BORDER_COLOR, C'71,85,105');
   ObjectSetInteger(0, obj, OBJPROP_SELECTABLE, false);
   ObjectSetInteger(0, obj, OBJPROP_STATE, false);
  }

void DrawButtons(const int n_open)
  {
   ObjectsDeleteAll(0, PREFIX + "btn");
   if(n_open < 2)
      return;
   int column = 0;
   Button(0, column++, "ทั้งหมด", clrSilver, picked == 0);
   for(int k = 0; k < SLOTS; k++)
     {
      if(open_id[k] < 0)
         continue;
      Trade t = trades[open_id[k]];
      Button(t.number, column++, Named(t, (t.side > 0) ? "BUY" : "SELL"), (t.side > 0) ? ClrBuy : ClrSell, t.opened == picked);
     }
  }

void DrawMarks()
  {
   ObjectsDeleteAll(0, PREFIX + "m_");
   for(int k = (picked > 0) ? 0 : MathMax(0, n_trades - InpMarks); k < n_trades; k++)
     {
      if(picked > 0 && trades[k].opened != picked)
         continue;
      Trade t = trades[k];
      int far_side = (t.side > 0) ? ANCHOR_LOWER : ANCHOR_UPPER;
      Mark((string)k + "_side", t.signal_time, t.signal_price, Named(t, (t.side > 0) ? "BUY" : "SELL"),
           (t.side > 0) ? ClrBuy : ClrSell, (t.side > 0) ? ANCHOR_UPPER : ANCHOR_LOWER);
      for(int h = 0; h < t.hits; h++)
         Mark((string)k + "_tp" + (string)h, t.hit_time[h], t.tp[h], Named(t, "TP" + (string)(h + 1)), ClrTP[h], far_side);
      if(t.end > 0)
         Mark((string)k + "_end", t.closed, t.out, Named(t, (t.end == 3) ? "SL" : "ปิด TP" + (string)(3 - t.end)),
              (t.end == 3) ? ClrSL : ClrTP[2 - t.end], (t.side > 0) ? ANCHOR_UPPER : ANCHOR_LOWER);
     }
  }

void Zone(const string name, const datetime t1, const datetime t2, const double p1, const double p2, const color clr)
  {
   string obj = PREFIX + "z_" + name;
   ObjectCreate(0, obj, OBJ_RECTANGLE, 0, t1, p1, t2, p2);
   ObjectSetInteger(0, obj, OBJPROP_COLOR, clr);
   ObjectSetInteger(0, obj, OBJPROP_FILL, true);
   ObjectSetInteger(0, obj, OBJPROP_BACK, true);
   ObjectSetInteger(0, obj, OBJPROP_SELECTABLE, false);
  }

void Level(const int k, const string name, const datetime t1, const datetime t2, const double price, const color clr)
  {
   string line = PREFIX + "z_line" + (string)k;
   ObjectCreate(0, line, OBJ_TREND, 0, t1, price, t2, price);
   ObjectSetInteger(0, line, OBJPROP_COLOR, clr);
   ObjectSetInteger(0, line, OBJPROP_STYLE, (k % 5 == 0) ? STYLE_SOLID : STYLE_DASH);
   ObjectSetInteger(0, line, OBJPROP_RAY_RIGHT, false);
   ObjectSetInteger(0, line, OBJPROP_SELECTABLE, false);

   string tag = PREFIX + "tag" + (string)k;
   if(ObjectFind(0, tag) < 0)
     {
      tags[k].Destroy();
      tags[k].CreateBitmap(0, 0, tag, t2, price, TAG_W, TAG_H, COLOR_FORMAT_ARGB_NORMALIZE);
      ObjectSetInteger(0, tag, OBJPROP_ANCHOR, ANCHOR_LEFT);
      ObjectSetInteger(0, tag, OBJPROP_SELECTABLE, false);
     }
   ObjectMove(0, tag, 0, t2, price);
   uint back = ColorToARGB(clr), white = ColorToARGB(clrWhite);
   tags[k].Erase(0);
   tags[k].FillTriangle(0, TAG_H / 2, 8, TAG_H / 2 - 7, 8, TAG_H / 2 + 7, back);
   tags[k].FillRectangle(8, 0, TAG_W - 1, TAG_H - 1, back);
   tags[k].FontSet("Tahoma", -80, FW_BOLD);
   tags[k].TextOut(8 + (TAG_W - 8) / 2, 2, name, white, TA_CENTER | TA_TOP);
   tags[k].TextOut(8 + (TAG_W - 8) / 2, 16, DoubleToString(price, _Digits), white, TA_CENTER | TA_TOP);
   tags[k].Update(false);
  }

//--- box number b (0 = newest); the zones stop at `fill_to`, the lines and price tags run on to `right`
void DrawBox(const int b, const datetime fill_to, const datetime right)
  {
   Trade t = trades[boxed[b]];
   string id = (string)b;
   if(fill_to > t.opened)
     {
      if(t.side * (t.entry - t.stop) > 0.0)               // SL at cost or better: nothing left to lose
         Zone("sl" + id, t.opened, fill_to, t.entry, t.stop, C'60,22,28');
      Zone("tp1" + id, t.opened, fill_to, t.entry, t.tp[0], C'12,52,38');
      Zone("tp2" + id, t.opened, fill_to, t.tp[0], t.tp[1], C'18,34,72');
      Zone("tp3" + id, t.opened, fill_to, t.tp[1], t.tp[2], C'62,40,12');
     }
   Level(5 * b, Named(t, (t.side > 0) ? "BUY" : "SELL"), t.opened, right, t.entry, ClrEntry);
   for(int k = 0; k < 3; k++)
      Level(5 * b + 2 + k, Named(t, "TP" + (string)(k + 1)), t.opened, right, t.tp[k], ClrTP[k]);
   Level(5 * b + 1, Named(t, "SL"), t.opened, right, t.stop, ClrSL);   // last: a moved SL covers the tag of the entry or TP1
  }

//--- empty space at the right edge: InpMargin, or more while the price tags need it
void MakeRoom(const int px)
  {
   double need = 100.0 * px / MathMax(1, ChartGetInteger(0, CHART_WIDTH_IN_PIXELS));
   double target = MathMin(50.0, MathMax(InpMargin, need));
   if(!InpFitBox || MathAbs(target - margin) < 0.01)
      return;                                             // nothing new: keep a margin set by hand
   margin = target;
   ChartSetInteger(0, CHART_SHIFT, true);
   ChartSetDouble(0, CHART_SHIFT_SIZE, target);
  }

//--- open trades only, or the picked one: a finished one keeps its TP / SL marks but no box
void DrawBoxes(const datetime now)
  {
   ObjectsDeleteAll(0, PREFIX + "z_");
   n_boxed = 0;
   for(int k = 0; k < SLOTS; k++)
     {
      if(open_id[k] < 0 || (picked > 0 && trades[open_id[k]].opened != picked))
         continue;
      int at = n_boxed++;
      for(; at > 0 && trades[boxed[at - 1]].opened < trades[open_id[k]].opened; at--)   // newest first
         boxed[at] = boxed[at - 1];
      boxed[at] = open_id[k];
     }
   for(int k = 5 * n_boxed; k < 5 * SLOTS; k++)
      tags[k].Destroy();
   int bar = PeriodSeconds();
   box_scale = (int)ChartGetInteger(0, CHART_SCALE);
   int bar_px = 1 << box_scale;
   MakeRoom((n_boxed > 1) ? 48 + n_boxed * (TAG_W + 8 + bar_px) : 0);
   if(n_boxed == 0)
      return;

   if(n_boxed == 1)
     {
      box_right = MathMax(now + 6 * bar, trades[boxed[0]].opened + 20 * bar);
      DrawBox(0, box_right, box_right);
      return;
     }
   datetime right = now + (40 / bar_px + 1) * bar;        // tags of an older trade stand right of the newer ones
   int column = ((TAG_W + 8) / bar_px + 1) * bar;
   box_right = right + (n_boxed - 1) * column;
   for(int b = n_boxed - 1; b > 0; b--)
      DrawBox(b, trades[boxed[b - 1]].opened, right + b * column);
   DrawBox(0, right, right);
  }

void Cell(const int x, const int y, const string text, const color clr, const uint align = TA_RIGHT)
  {
   panel.TextOut(x, y, text, ColorToARGB(clr), align | TA_VCENTER);
  }

void DrawPanel(const bool full)
  {
   int total = 0, wins = 0, count[4] = {0, 0, 0, 0};      // rows: TP3, back to TP2, back to TP1, SL
   double sum[4] = {0.0, 0.0, 0.0, 0.0}, won = 0.0, lost = 0.0;
   for(int k = 0; k < n_trades; k++)
     {
      if(trades[k].active || trades[k].dropped)
         continue;
      double result = trades[k].side * (trades[k].out - trades[k].entry);
      total++;
      count[trades[k].end]++;
      sum[trades[k].end] += result;
      if(result > 0.0)
        {
         wins++;
         won += result;
        }
      else
         lost -= result;
     }
   double average = (total > 0) ? (won - lost) / total : 0.0;
   if(full)
      PrintFormat("CT Signal %s %s: from %s, finished %d, TP3 %d, back to TP2 %d, back to TP1 %d, SL %d, wins %d, average %.4f",
                  _Symbol, StringSubstr(EnumToString(_Period), 7), TimeToString(stats_start), total, count[0], count[1], count[2],
                  count[3], wins, average);

   string obj = PREFIX + "panel";
   panel.Destroy();
   panel.CreateBitmapLabel(0, 0, obj, 0, 0, PANEL_W, PANEL_H, COLOR_FORMAT_ARGB_NORMALIZE);
   ObjectSetInteger(0, obj, OBJPROP_CORNER, CORNER_LEFT_LOWER);
   ObjectSetInteger(0, obj, OBJPROP_ANCHOR, ANCHOR_LEFT_LOWER);
   ObjectSetInteger(0, obj, OBJPROP_XDISTANCE, 8);
   ObjectSetInteger(0, obj, OBJPROP_YDISTANCE, 8);
   ObjectSetInteger(0, obj, OBJPROP_SELECTABLE, false);
   uint border = ColorToARGB(C'71,85,105');
   int sum_y = 30 + 4 * 31;
   panel.Erase(ColorToARGB(C'15,20,30'));
   panel.FillRectangle(0, 0, 112, 30, ColorToARGB(C'67,56,202'));
   panel.FillRectangle(112, sum_y, PANEL_W - 1, PANEL_H - 1, ColorToARGB(C'30,38,56'));
   panel.Rectangle(0, 0, PANEL_W - 1, PANEL_H - 1, border);
   panel.LineVertical(112, 0, PANEL_H - 1, border);
   panel.LineHorizontal(0, PANEL_W - 1, sum_y, border);

   string status = "";
   int buys = 0, n_open = 0;
   for(int j = 0; j < SLOTS; j++)
     {
      if(open_id[j] < 0)
         continue;
      n_open++;
      status += (status == "" ? "" : "  ") + Named(trades[open_id[j]], trades[open_id[j]].side > 0 ? "BUY" : "SELL");
      if(trades[open_id[j]].side > 0)
         buys++;
     }
   if(n_open == 0)
      status = "รอสัญญาณใหม่";
   if(n_open == 1)
      status = "เปิดอยู่ " + status;
   if(n_open > 2)                                         // the numbers do not fit in the cell
      status = "BUY " + (string)buys + "  SELL " + (string)(n_open - buys);

   panel.FontSet("Tahoma", -100, FW_BOLD);
   Cell(56, 15, "CT SIGNAL", clrWhite, TA_CENTER);
   Cell(56, 54, (string)total + " ไม้", clrWhite, TA_CENTER);
   panel.FontSet("Tahoma", -80);
   Cell(56, 82, "ตั้งแต่ " + TimeToString(stats_start, TIME_DATE), clrSilver, TA_CENTER);
   Cell(56, 104, "รวม Spread แล้ว", clrSilver, TA_CENTER);
   Cell(56, 132, status, (n_open == 0) ? clrSilver : clrWhite, TA_CENTER);
   Cell(56, sum_y + 16, "ผลในอดีตเท่านั้น", clrSilver, TA_CENTER);

   Cell(124, 15, "จบที่", clrSilver, TA_LEFT);
   Cell(232, 15, "ไม้", clrSilver);
   Cell(380, 15, "สัดส่วน", clrSilver);
   Cell(490, 15, "ได้เฉลี่ย $", clrSilver);

   panel.FontSet("Tahoma", -90, FW_BOLD);
   for(int k = 0; k < 4; k++)
     {
      int y = 30 + k * 31, mid = y + 15;
      color clr = (k < 3) ? ClrTP[2 - k] : ClrSL;
      double share = (total > 0) ? (double)count[k] / total : 0.0;
      panel.LineHorizontal(112, PANEL_W - 1, y, border);
      Cell(124, mid, (k == 0) ? "TP3" : (k == 3) ? "SL" : "ย่อ TP" + (string)(3 - k), clr, TA_LEFT);
      Cell(232, mid, (string)count[k], clrWhite);
      panel.FillRectangle(244, mid - 6, 324, mid + 6, ColorToARGB(C'40,48,62'));
      panel.FillRectangle(244, mid - 6, 244 + (int)MathRound(80 * share), mid + 6, ColorToARGB(clr));
      Cell(380, mid, DoubleToString(100 * share, 1) + "%", clrWhite);
      Cell(490, mid, (count[k] > 0) ? StringFormat("%+.2f", sum[k] / count[k]) : "-", (sum[k] > 0.0) ? ClrBuy : ClrSell);
     }
   int losses = total - wins;
   double win = (wins > 0) ? won / wins : 0.0, loss = (losses > 0) ? lost / losses : 0.0;
   Cell(124, sum_y + 16, "ชนะ " + DoubleToString((total > 0) ? 100.0 * wins / total : 0.0, 1) + "%", clrWhite, TA_LEFT);
   Cell(342, sum_y + 16, "ต้องเกิน " + DoubleToString((win + loss > 0.0) ? 100.0 * loss / (win + loss) : 0.0, 1) + "%", clrSilver);
   Cell(490, sum_y + 16, "เฉลี่ย " + StringFormat("%+.2f", average) + " $", (average > 0.0) ? ClrBuy : ClrSell);
   panel.Update(false);
  }
//+------------------------------------------------------------------+

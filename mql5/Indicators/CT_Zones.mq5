//+------------------------------------------------------------------+
//| CT_Zones.mq5 - supply / demand zones and fair value gaps         |
//| Same rules as lab_bot (tools/strategy/swing_break_sd.py for      |
//| supply/demand, lab_bot/engine.py for FVG), applied to the        |
//| chart timeframe. Only closed bars are used.                      |
//| A zone is removed when a bar closes through it or it gets old.   |
//+------------------------------------------------------------------+
#property indicator_chart_window
#property indicator_plots 0

input bool   InpShowSD       = true;  // Show supply / demand
input bool   InpShowFVG      = true;  // Show FVG
input int    InpMaxZones     = 3;     // Newest zones per type and side
input int    InpMaxAge       = 192;   // Zone expires after this many bars
input int    InpAtrPeriod    = 14;    // ATR period
input double InpSdImpulseAtr = 1.2;   // S/D: impulse body, x ATR
input double InpSdBaseAtr    = 0.5;   // S/D: base bar body, x ATR
input int    InpSdBaseBars   = 3;     // S/D: most base bars
input double InpFvgGapAtr    = 0.2;   // FVG: smallest gap, x ATR
input double InpFvgBodyAtr   = 0.8;   // FVG: middle bar body, x ATR
input color  InpDemandColor  = C'20,70,45';   // Demand
input color  InpSupplyColor  = C'90,35,35';   // Supply
input color  InpBullFvgColor = C'30,60,110';  // Bullish FVG
input color  InpBearFvgColor = C'100,70,20';  // Bearish FVG

#define PREFIX "CT_Zones_"

datetime last_bar = 0;

int OnInit()
  {
   if(InpMaxZones < 1 || InpMaxAge < 1 || InpAtrPeriod < 1 || InpSdBaseBars < 1)
      return(INIT_PARAMETERS_INCORRECT);
   last_bar = 0;
   IndicatorSetString(INDICATOR_SHORTNAME, "CT Zones");
   return(INIT_SUCCEEDED);
  }

void OnDeinit(const int reason)
  {
   ObjectsDeleteAll(0, PREFIX);
   ChartRedraw();
  }

// true when a later closed bar closed beyond the far side of the zone
bool Broken(const double &close[], const int from, const int last,
            const bool buy_side, const double lo, const double hi)
  {
   for(int j = from; j <= last; j++)
      if((buy_side && close[j] < lo) || (!buy_side && close[j] > hi))
         return(true);
   return(false);
  }

void DrawZone(const string name, const string label, const datetime t1, const datetime t2,
              const double lo, const double hi, const color clr)
  {
   string box = PREFIX + name;
   ObjectCreate(0, box, OBJ_RECTANGLE, 0, t1, hi, t2, lo);
   ObjectSetInteger(0, box, OBJPROP_COLOR, clr);
   ObjectSetInteger(0, box, OBJPROP_FILL, true);
   ObjectSetInteger(0, box, OBJPROP_BACK, true);
   ObjectSetInteger(0, box, OBJPROP_SELECTABLE, false);

   string text = box + "_text";
   // a few bars right of the newest bar, so it stays inside the chart shift
   ObjectCreate(0, text, OBJ_TEXT, 0, t2 - 3 * PeriodSeconds(), hi);
   ObjectSetString(0, text, OBJPROP_TEXT, label);
   ObjectSetString(0, text, OBJPROP_FONT, "Tahoma");
   ObjectSetInteger(0, text, OBJPROP_FONTSIZE, 8);
   ObjectSetInteger(0, text, OBJPROP_ANCHOR, ANCHOR_RIGHT_UPPER);
   ObjectSetInteger(0, text, OBJPROP_COLOR, clrSilver);
   ObjectSetInteger(0, text, OBJPROP_SELECTABLE, false);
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
   if(prev_calculated > 0 && time[rates_total - 1] == last_bar)
      return(rates_total);
   last_bar = time[rates_total - 1];
   ObjectsDeleteAll(0, PREFIX);

   int last = rates_total - 2;                            // newest closed bar
   int first = MathMax(1, last - InpMaxAge - 10 * InpAtrPeriod);
   if(last - first <= InpAtrPeriod + 2)
      return(rates_total);

   double atr[];
   ArrayResize(atr, rates_total);
   ArrayInitialize(atr, 0.0);
   double sum = 0.0;
   for(int i = first; i <= last; i++)
     {
      double tr = MathMax(high[i], close[i - 1]) - MathMin(low[i], close[i - 1]);
      int k = i - first + 1;
      if(k <= InpAtrPeriod)
        {
         sum += tr;
         atr[i] = sum / k;
        }
      else
         atr[i] = (atr[i - 1] * (InpAtrPeriod - 1) + tr) / InpAtrPeriod;
     }

   datetime right = time[rates_total - 1] + 8 * PeriodSeconds();
   int n_demand = 0, n_supply = 0, n_bull = 0, n_bear = 0;

   // newest first, so the limit keeps the most recent zones
   int oldest = MathMax(first + InpAtrPeriod, last - InpMaxAge);
   for(int i = last; i >= oldest; i--)
     {
      double ref = atr[i - 1];
      if(InpShowFVG && i - 2 >= 0)
        {
         double body = close[i - 1] - open[i - 1];
         if(low[i] - high[i - 2] >= InpFvgGapAtr * ref && low[i] > high[i - 2] &&
            body >= InpFvgBodyAtr * ref && n_bull < InpMaxZones &&
            !Broken(close, i + 1, last, true, high[i - 2], low[i]))
           {
            n_bull++;
            DrawZone("bull" + (string)n_bull, "FVG ขาขึ้น", time[i - 2], right, high[i - 2], low[i], InpBullFvgColor);
           }
         if(low[i - 2] - high[i] >= InpFvgGapAtr * ref && low[i - 2] > high[i] &&
            -body >= InpFvgBodyAtr * ref && n_bear < InpMaxZones &&
            !Broken(close, i + 1, last, false, high[i], low[i - 2]))
           {
            n_bear++;
            DrawZone("bear" + (string)n_bear, "FVG ขาลง", time[i - 2], right, high[i], low[i - 2], InpBearFvgColor);
           }
        }

      double impulse = close[i] - open[i];
      if(!InpShowSD || MathAbs(impulse) < InpSdImpulseAtr * ref)
         continue;
      int count = 0;
      double lo = DBL_MAX, hi = -DBL_MAX;
      for(int j = i - 1; j >= 0 && count < InpSdBaseBars && MathAbs(close[j] - open[j]) <= InpSdBaseAtr * ref; j--)
        {
         lo = MathMin(lo, low[j]);
         hi = MathMax(hi, high[j]);
         count++;
        }
      if(count == 0)
         continue;
      bool buy_side = (impulse > 0);
      if((buy_side ? n_demand : n_supply) >= InpMaxZones || Broken(close, i + 1, last, buy_side, lo, hi))
         continue;
      if(buy_side)
         DrawZone("demand" + (string)(++n_demand), "Demand", time[i - count], right, lo, hi, InpDemandColor);
      else
         DrawZone("supply" + (string)(++n_supply), "Supply", time[i - count], right, lo, hi, InpSupplyColor);
     }

   ChartRedraw();
   return(rates_total);
  }

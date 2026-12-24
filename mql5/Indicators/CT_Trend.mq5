//+------------------------------------------------------------------+
//| CT_Trend.mq5 - trend lines through the last two swings           |
//| Swings use the same rule as CT_Swing.mq5: the only highest or    |
//| lowest bar within InpWindow closed bars on each side.            |
//| UP   = higher swing high and higher swing low                    |
//| DOWN = lower swing high and lower swing low                      |
//| anything else = SIDEWAYS                                         |
//| The lines move when a new swing is confirmed.                    |
//+------------------------------------------------------------------+
#property indicator_chart_window
#property indicator_plots 0

input int   InpWindow    = 5;            // Bars on each side of a swing
input int   InpLookback  = 500;          // Bars to search for swings
input color InpHighColor = clrOrangeRed; // Line through swing highs
input color InpLowColor  = clrLime;      // Line through swing lows
input int   InpFontSize  = 14;           // Trend text size

#define PREFIX "CT_Trend_"

datetime last_bar = 0;

int OnInit()
  {
   if(InpWindow < 1 || InpLookback < 4 * InpWindow)
      return(INIT_PARAMETERS_INCORRECT);
   last_bar = 0;
   IndicatorSetString(INDICATOR_SHORTNAME, "CT Trend(" + IntegerToString(InpWindow) + ")");
   return(INIT_SUCCEEDED);
  }

void OnDeinit(const int reason)
  {
   ObjectsDeleteAll(0, PREFIX);
   ChartRedraw();
  }

void DrawLine(const string name, const datetime t1, const double p1,
              const datetime t2, const double p2, const color clr)
  {
   if(ObjectFind(0, name) < 0)
     {
      ObjectCreate(0, name, OBJ_TREND, 0, t1, p1, t2, p2);
      ObjectSetInteger(0, name, OBJPROP_WIDTH, 2);
      ObjectSetInteger(0, name, OBJPROP_RAY_RIGHT, true);
      ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
     }
   ObjectMove(0, name, 0, t1, p1);
   ObjectMove(0, name, 1, t2, p2);
   ObjectSetInteger(0, name, OBJPROP_COLOR, clr);
  }

void DrawText(const string text, const color clr)
  {
   string name = PREFIX + "text";
   if(ObjectFind(0, name) < 0)
     {
      ObjectCreate(0, name, OBJ_LABEL, 0, 0, 0);
      ObjectSetInteger(0, name, OBJPROP_CORNER, CORNER_LEFT_UPPER);
      ObjectSetInteger(0, name, OBJPROP_XDISTANCE, 10);
      ObjectSetInteger(0, name, OBJPROP_YDISTANCE, 80);
      ObjectSetString(0, name, OBJPROP_FONT, "Tahoma");
      ObjectSetInteger(0, name, OBJPROP_SELECTABLE, false);
     }
   ObjectSetInteger(0, name, OBJPROP_FONTSIZE, InpFontSize);
   ObjectSetInteger(0, name, OBJPROP_COLOR, clr);
   ObjectSetString(0, name, OBJPROP_TEXT, text);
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

   int hi[2], lo[2];   // [0] = newest swing, [1] = the one before
   int n_hi = 0, n_lo = 0;
   int oldest = MathMax(InpWindow, rates_total - InpLookback);

   // the last bar (rates_total - 1) is still forming and is never used
   for(int i = rates_total - 2 - InpWindow; i >= oldest && (n_hi < 2 || n_lo < 2); i--)
     {
      bool is_high = true;
      bool is_low  = true;
      for(int j = i - InpWindow; j <= i + InpWindow; j++)
        {
         if(j == i)
            continue;
         if(high[j] >= high[i])
            is_high = false;
         if(low[j] <= low[i])
            is_low = false;
        }
      if(is_high && n_hi < 2)
         hi[n_hi++] = i;
      if(is_low && n_lo < 2)
         lo[n_lo++] = i;
     }

   if(n_hi < 2 || n_lo < 2)
     {
      ObjectsDeleteAll(0, PREFIX);
      DrawText("ข้อมูลไม่พอ", clrGray);
      return(rates_total);
     }

   DrawLine(PREFIX + "high", time[hi[1]], high[hi[1]], time[hi[0]], high[hi[0]], InpHighColor);
   DrawLine(PREFIX + "low", time[lo[1]], low[lo[1]], time[lo[0]], low[lo[0]], InpLowColor);

   if(high[hi[0]] > high[hi[1]] && low[lo[0]] > low[lo[1]])
      DrawText("ขาขึ้น (UP)", clrLime);
   else if(high[hi[0]] < high[hi[1]] && low[lo[0]] < low[lo[1]])
      DrawText("ขาลง (DOWN)", clrOrangeRed);
   else
      DrawText("ไซด์เวย์ (SIDEWAYS)", clrGold);

   ChartRedraw();
   return(rates_total);
  }

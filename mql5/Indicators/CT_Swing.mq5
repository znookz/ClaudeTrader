//+------------------------------------------------------------------+
//| CT_Swing.mq5 - swing high / swing low arrows                     |
//| Same rule as tools/analysis/indicators.py pivots():              |
//| the only highest/lowest bar within InpWindow bars on each side.  |
//| An arrow appears after InpWindow later bars have closed and      |
//| never moves afterwards (no repaint).                             |
//+------------------------------------------------------------------+
#property indicator_chart_window
#property indicator_buffers 2
#property indicator_plots   2

#property indicator_label1  "Swing High"
#property indicator_type1   DRAW_ARROW
#property indicator_color1  clrOrangeRed
#property indicator_width1  3

#property indicator_label2  "Swing Low"
#property indicator_type2   DRAW_ARROW
#property indicator_color2  clrLime
#property indicator_width2  3

input int InpWindow  = 5;   // Bars on each side
input int InpShiftPx = 12;  // Arrow distance from the bar (pixels)

double HighBuffer[];
double LowBuffer[];

int OnInit()
  {
   if(InpWindow < 1)
      return(INIT_PARAMETERS_INCORRECT);

   SetIndexBuffer(0, HighBuffer, INDICATOR_DATA);
   SetIndexBuffer(1, LowBuffer, INDICATOR_DATA);

   PlotIndexSetInteger(0, PLOT_ARROW, 234);              // arrow down
   PlotIndexSetInteger(1, PLOT_ARROW, 233);              // arrow up
   PlotIndexSetInteger(0, PLOT_ARROW_SHIFT, -InpShiftPx);
   PlotIndexSetInteger(1, PLOT_ARROW_SHIFT, InpShiftPx);
   PlotIndexSetDouble(0, PLOT_EMPTY_VALUE, EMPTY_VALUE);
   PlotIndexSetDouble(1, PLOT_EMPTY_VALUE, EMPTY_VALUE);

   IndicatorSetString(INDICATOR_SHORTNAME, "CT Swing(" + IntegerToString(InpWindow) + ")");
   return(INIT_SUCCEEDED);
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
   int clear_from = (prev_calculated > 0) ? prev_calculated : 0;
   for(int i = clear_from; i < rates_total; i++)
     {
      HighBuffer[i] = EMPTY_VALUE;
      LowBuffer[i]  = EMPTY_VALUE;
     }

   int first = InpWindow;
   if(prev_calculated > 0)
      first = MathMax(InpWindow, prev_calculated - InpWindow - 2);

   // the last bar (rates_total - 1) is still forming and is never used
   for(int i = first; i + InpWindow <= rates_total - 2; i++)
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
      HighBuffer[i] = is_high ? high[i] : EMPTY_VALUE;
      LowBuffer[i]  = is_low ? low[i] : EMPTY_VALUE;
     }

   return(rates_total);
  }

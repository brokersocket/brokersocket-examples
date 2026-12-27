// A small Expert Advisor for the hosted EAs example.
// It prints one line when it starts and does nothing on each tick.

int OnInit()
{
   Print("Sample EA started on ", _Symbol, " ", EnumToString(_Period));
   return(INIT_SUCCEEDED);
}

void OnTick()
{
   // Nothing to do: this sample never trades.
}

class UETimer extends Actor;

static function UETimer CreateUETimer()
{
    local WorldInfo World;

    World = class'Engine.WorldInfo'.static.GetWorldInfo();
    if (World == none)
    {
        return none;
    }

    return UETimer(World.Spawn(class'UETimer'));
}

function Start(float Duration, optional bool bLoop)
{
    SetTimer(Duration, bLoop, 'OnFinish', self);
}

function Stop()
{
    ClearTimer('OnFinish', self);
}

function Pause()
{
    PauseTimer(true, 'OnFinish', self);
}

function Resume()
{
    PauseTimer(false, 'OnFinish', self);
}

function bool IsRunning()
{
    return IsTimerActive('OnFinish', self);
}

function float GetElapsed()
{
    return GetTimerCount('OnFinish', self);
}

function float GetDuration()
{
    return GetTimerRate('OnFinish', self);
}

function float GetRemaining()
{
    return GetRemainingTimeForTimer('OnFinish', self);
}

function OnFinish()
{
}

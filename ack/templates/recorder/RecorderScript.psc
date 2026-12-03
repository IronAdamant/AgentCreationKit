Scriptname {{NAMESPACE}}:RecorderScript extends Quest
{Debug recorder for {{MOD}}, for testing only ({{PLUGIN}}; never part of a release). Writes
Documents\My Games\{{MY_GAMES}}\Logs\Script\User\{{LOG}}.0.log. Needs Papyrus logging on (python -m ack papyrus-log on)
and a debug compile (Debug.TraceUser is stripped from release builds).

Made by `python -m ack recorder new`. Poll() runs every PollInterval seconds: add what your mod should be doing, and
Log() only what changed, so the log reads as a story of the test rather than a wall of repeats. The pattern that found
Sandbox Room's spawn infighting: one line per state change of each thing watched, and one line per event of interest
(hits, activations) with both sides' state at that moment.}

float Property PollInterval = 0.5 Auto Const
string Property LogName = "{{LOG}}" AutoReadOnly

string lastCell          ; what Poll() saw last, to log only changes

Event OnInit()
	Log("{{MOD}} debug recorder started")
	StartTimer(PollInterval)
EndEvent

Event OnTimer(int aiTimerID)
	Poll()
	StartTimer(PollInterval)
EndEvent

; Called every PollInterval seconds. Log what changed since the last call.
Function Poll()
	Actor player = Game.GetPlayer()
	string where = "" + player.GetParentCell()
	If where != lastCell
		lastCell = where
		Log("player in " + where + " at " + (player.GetPositionX() as int) + ", " + (player.GetPositionY() as int) + ", " + (player.GetPositionZ() as int))
	EndIf
	; Example: watch your mod's objects here (a quest's aliases, a manager script's getters, ...), keeping the last
	; logged state of each in an array beside it, and Log() when it differs.
EndFunction

; One line in the user log. Opening it each time is cheap and survives a reload (a new game session closes it).
Function Log(string asLine)
	Debug.OpenUserLog(LogName)
	Debug.TraceUser(LogName, asLine)
EndFunction

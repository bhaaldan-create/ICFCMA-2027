$ErrorActionPreference = "Stop"
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$history = [Windows.UI.Notifications.ToastNotificationManager]::History.GetHistory("ICFCMA.2027.Conference")
$count = 0
foreach ($item in $history) { $count++ }
Write-Output ("history_count=" + $count)

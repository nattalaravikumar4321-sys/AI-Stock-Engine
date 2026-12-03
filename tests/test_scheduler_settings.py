"""Check the deployment XML contract that failed on the user's Windows laptop."""

import re
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest


@pytest.mark.parametrize("repeat", [False, True])
def test_registered_xml_explicitly_allows_battery_and_late_start_without_relaxing_runtime_limits(repeat):
    source = (Path(__file__).resolve().parents[1] / "install_scheduler.ps1").read_text()
    template = re.search(r'\$xml = @"\n(.*?)\n"@', source, re.S).group(1)
    values = {
        "boundary": "2026-11-16T09:35:00+05:30",
        "repetition": "<Repetition><Interval>PT5M</Interval><Duration>PT5H55M</Duration><StopAtDurationEnd>true</StopAtDurationEnd></Repetition>"
        if repeat
        else "",
        "escapedPython": "C:\\AI-Stock-Engine\\"
        + re.search(r"\$pythonPath = Join-Path \$projectPath '([^']+)'", source).group(1),
        "escapedArguments": "scheduled_report.py intraday --alerts",
        "escapedWork": "C:\\AI-Stock-Engine",
    }
    for key, value in values.items():
        template = template.replace("$" + key, value)
    task = ET.fromstring(template)
    ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    settings = task.find("t:Settings", ns)
    expected = {
        "DisallowStartIfOnBatteries": "false",
        "StopIfGoingOnBatteries": "false",
        "StartWhenAvailable": "true",
        "RunOnlyIfNetworkAvailable": "true",
        "MultipleInstancesPolicy": "IgnoreNew",
        "ExecutionTimeLimit": "PT20M",
        "Enabled": "true",
    }
    for key, value in expected.items():
        assert settings.find("t:" + key, ns).text == value
    assert task.find("t:Principals/t:Principal/t:LogonType", ns).text == "InteractiveToken"
    assert task.find("t:Actions/t:Exec/t:Command", ns).text.endswith("\\Scripts\\pythonw.exe")
    assert task.find("t:Triggers/t:CalendarTrigger/t:StartBoundary", ns).text.endswith("+05:30")
    assert (task.find("t:Triggers/t:CalendarTrigger/t:Repetition", ns) is not None) == repeat

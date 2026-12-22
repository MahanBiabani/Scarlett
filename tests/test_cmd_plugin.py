import asyncio
import os
import platform

import pytest

from plugins.cmd import format_result
from plugins.cmd.plugin import CmdAgent

pytestmark = pytest.mark.skipif(platform.system() == "Windows", reason="bash commands")


@pytest.mark.parametrize("command", [
    "rm -rf /", "rm  -rf  /", "rm -fr /", "sudo rm -r -f /*", "rm -rf ~",
    "sudo reboot", "ls; shutdown -h now", "mkfs.ext4 /dev/sda1", ":(){ :|:& };:",
])
def test_blocks_disasters(command):
    assert CmdAgent().is_dangerous(command)


@pytest.mark.parametrize("command", ["echo reboot", "rm -rf /tmp/x", "grep shutdown log.txt", "dd if=a of=b"])
def test_allows_harmless(command):
    assert not CmdAgent().is_dangerous(command)


def test_interactive():
    agent = CmdAgent()
    for command in ["python3", "sudo python3", "vim a", "python -i x.py"]:
        assert agent.is_interactive(command), command
    for command in ["python3 x.py", "ls | less", "echo x | python3", "man_tool"]:
        assert not agent.is_interactive(command), command


async def test_cd_and_compound_cd(tmp_path):
    agent, before = CmdAgent(), os.getcwd()
    result = await agent.execute_command(f"cd {tmp_path} && pwd")
    assert result["output"] == str(tmp_path) and agent.current_dir == before
    await agent.execute_command(f"cd '{tmp_path}'")
    assert agent.current_dir == str(tmp_path) and os.getcwd() == before


async def test_cwd_argument_and_exit_code(tmp_path):
    agent = CmdAgent()
    assert (await agent.execute_command("pwd", cwd=str(tmp_path)))["output"] == str(tmp_path)
    result = await agent.execute_command("false")
    assert "exit code 1" in format_result(result)


async def test_does_not_block_and_kills_children(tmp_path):
    agent, ticks = CmdAgent(timeout=1), 0
    marker = tmp_path / "survived"

    async def tick():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.1)
            ticks += 1

    ticker = asyncio.create_task(tick())
    result = await agent.execute_command(f"echo hi; (sleep 2; touch {marker}) & sleep 10")
    ticker.cancel()
    await asyncio.sleep(1.5)
    assert "timed out" in result["error"] and "hi" in result["error"]
    assert ticks >= 5 and not marker.exists()


def test_truncation_keeps_the_end():
    assert format_result({"output": "a" * 9000 + "THE END"}).endswith("THE END")

"""Gateway restart tool."""

import asyncio
import sys
from typing import Any

from loguru import logger

from nanobot.agent.tools.base import Tool


class RestartGatewayTool(Tool):
    """Tool to restart the nanobot gateway service."""
    
    def __init__(self, timeout: int = 10):
        self.timeout = timeout
    
    @property
    def name(self) -> str:
        return "restart_gateway"
    
    @property
    def description(self) -> str:
        return "Gracefully restart the nanobot gateway service. Use when code has been updated and needs to take effect."
    
    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "force": {
                    "type": "boolean",
                    "description": "Force kill with SIGKILL instead of graceful SIGTERM",
                    "default": False
                }
            },
            "required": []
        }
    
    async def execute(self, force: bool = False, **kwargs: Any) -> str:
        """Restart the gateway service.
        
        Spawns 'nanobot gateway --force' as a detached subprocess.
        The new gateway process will kill old ones and take over.
        """
        try:
            # Build command - use same Python interpreter
            cmd = [sys.executable, "-m", "nanobot", "gateway", "--force"]
            if force:
                # Pass force twice if requested
                cmd.append("--force")
            
            logger.info(f"Restarting gateway with command: {' '.join(cmd)}")
            
            # Spawn detached process - new gateway will kill old ones
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=None, # Inherit or let it go to background
                stderr=None,
                start_new_session=True,  # Detach from current process
            )
            # Don't wait - let it run independently
            
            logger.info(f"Spawned gateway restart: PID {process.pid}")
            
            return (
                f"🔄 Gateway restart initiated!\n"
                f"- New gateway PID: {process.pid}\n"
                f"- Mode: {'force kill (SIGKILL)' if force else 'graceful (SIGTERM)'}\n"
                f"- New gateway will kill old ones and take over\n\n"
                f"Note: This conversation will disconnect momentarily."
            )
                
        except Exception as e:
            logger.exception("Failed to restart gateway")
            return f"Error restarting gateway: {str(e)}"

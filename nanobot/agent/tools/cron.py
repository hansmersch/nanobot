"""Cron tool for scheduling reminders and tasks."""

from typing import Any

from nanobot.agent.tools.base import Tool
from nanobot.cron.service import CronService
from nanobot.cron.types import CronSchedule, DeliverTo


class CronTool(Tool):
    """Tool to schedule reminders and recurring tasks."""
    
    def __init__(self, cron_service: CronService):
        self._cron = cron_service
        self._channel = ""
        self._chat_id = ""
    
    def set_context(self, channel: str, chat_id: str) -> None:
        """Set the current session context for delivery."""
        self._channel = channel
        self._chat_id = chat_id
    
    @property
    def name(self) -> str:
        return "cron"
    
    @property
    def description(self) -> str:
        return "Schedule reminders and recurring tasks. Actions: add, list, remove."
    
    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["add", "list", "remove"],
                    "description": "Action to perform"
                },
                "message": {
                    "type": "string",
                    "description": "Reminder message (for add)"
                },
                "every_seconds": {
                    "type": "integer",
                    "description": "Interval in seconds (for recurring tasks)"
                },
                "cron_expr": {
                    "type": "string",
                    "description": "Cron expression like '0 9 * * *' (for scheduled tasks)"
                },
                "job_id": {
                    "type": "string",
                    "description": "Job ID (for remove)"
                },
                "once": {
                    "type": "boolean",
                    "description": "If true, job runs once and is automatically deleted after execution"
                },
                "deliver_to": {
                    "type": "string",
                    "enum": ["agent", "telegram", "both"],
                    "description": "Who receives the message: 'agent' (process through agent), 'telegram' (send directly to telegram), 'both' (send to both). REQUIRED for add action."
                },
                "channel": {
                    "type": "string",
                    "description": "Channel to deliver the message to (e.g. 'telegram', 'whatsapp', 'discord'). REQUIRED if deliver_to is 'telegram' or 'both'."
                },
                "to": {
                    "type": "string",
                    "description": "Recipient ID for the message (e.g. chat_id, phone number). REQUIRED if deliver_to is 'telegram' or 'both'."
                }
            },
            "required": ["action"]
        }
    
    async def execute(
        self,
        action: str,
        message: str = "",
        every_seconds: int | None = None,
        cron_expr: str | None = None,
        job_id: str | None = None,
        once: bool = False,
        deliver_to: DeliverTo | None = None,
        channel: str | None = None,
        to: str | None = None,
        **kwargs: Any
    ) -> str:
        if action == "add":
            return self._add_job(message, every_seconds, cron_expr, once, deliver_to, channel, to)
        elif action == "list":
            return self._list_jobs()
        elif action == "remove":
            return self._remove_job(job_id)
        return f"Unknown action: {action}"
    
    def _add_job(self, message: str, every_seconds: int | None, cron_expr: str | None, once: bool = False, deliver_to: DeliverTo | None = None, channel: str | None = None, to: str | None = None) -> str:
        if not message:
            return "Error: message is required for add"
        
        # deliver_to is REQUIRED
        if not deliver_to:
            return "Error: deliver_to is required. Must be 'agent', 'telegram', or 'both'"
        
        # Validate deliver_to value
        if deliver_to not in ("agent", "telegram", "both"):
            return f"Error: deliver_to must be 'agent', 'telegram', or 'both', got '{deliver_to}'"
        
        # channel and to are REQUIRED if deliver_to is 'telegram' or 'both'
        if deliver_to in ("telegram", "both"):
            if not channel:
                return "Error: channel is required when deliver_to is 'telegram' or 'both' (e.g. 'telegram', 'whatsapp', 'discord')"
            if not to:
                return "Error: to (recipient ID) is required when deliver_to is 'telegram' or 'both'"
        
        # Build schedule
        if every_seconds:
            schedule = CronSchedule(kind="every", every_ms=every_seconds * 1000)
        elif cron_expr:
            schedule = CronSchedule(kind="cron", expr=cron_expr)
        else:
            return "Error: either every_seconds or cron_expr is required"
        
        job = self._cron.add_job(
            name=message[:30],
            schedule=schedule,
            message=message,
            deliver_to=deliver_to,
            channel=channel,
            to=to,
            delete_after_run=once,
        )
        once_info = " (one-shot)" if once else ""
        target_info = f" → {deliver_to}"
        if deliver_to in ("telegram", "both") and channel and to:
            target_info = f" → {deliver_to} ({channel}:{to})"
        return f"Created job '{job.name}' (id: {job.id}){target_info}{once_info}"
    
    def _list_jobs(self) -> str:
        jobs = self._cron.list_jobs()
        if not jobs:
            return "No scheduled jobs."
        lines = []
        for j in jobs:
            # Build schedule info
            if j.schedule.kind == "every" and j.schedule.every_ms:
                schedule_info = f"every {j.schedule.every_ms // 1000}s"
            elif j.schedule.kind == "cron" and j.schedule.expr:
                schedule_info = f"cron: {j.schedule.expr}"
            else:
                schedule_info = j.schedule.kind
            
            # Build delivery info
            deliver_info = f"deliver_to: {j.payload.deliver_to}"
            if j.payload.channel:
                deliver_info += f", channel: {j.payload.channel}"
            if j.payload.to:
                deliver_info += f", to: {j.payload.to}"
            
            lines.append(f"- {j.name} (id: {j.id}, {schedule_info}, {deliver_info})")
        return "Scheduled jobs:\n" + "\n".join(lines)
    
    def _remove_job(self, job_id: str | None) -> str:
        if not job_id:
            return "Error: job_id is required for remove"
        if self._cron.remove_job(job_id):
            return f"Removed job {job_id}"
        return f"Job {job_id} not found"

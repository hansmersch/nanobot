"""Agent loop: the core processing engine."""

import asyncio
import json
from pathlib import Path
from typing import Any

from loguru import logger

from nanobot.bus.events import InboundMessage, OutboundMessage
from nanobot.bus.queue import MessageBus
from nanobot.providers.base import LLMProvider
from nanobot.agent.context import ContextBuilder
from nanobot.agent.tools.registry import ToolRegistry
from nanobot.agent.tools.filesystem import ReadFileTool, WriteFileTool, EditFileTool, ListDirTool
from nanobot.agent.tools.shell import ExecTool
from nanobot.agent.tools.web import WebSearchTool, WebFetchTool
from nanobot.agent.tools.message import MessageTool
from nanobot.agent.tools.spawn import SpawnTool
from nanobot.agent.tools.cron import CronTool
from nanobot.agent.tools.gateway import RestartGatewayTool
from nanobot.agent.tools.ipython import IPythonTool
from nanobot.agent.tools.models import ChangeModelTool, ListModelsTool, TestModelTool, AddModelTool
from nanobot.agent.tools.context import ClearContextTool, CompactContextTool
from nanobot.agent.job_tracker import job_manager, ToolCallStatus
from nanobot.agent.subagent import SubagentManager
from nanobot.session.manager import SessionManager
from nanobot.system.hooks import hook_manager


class AgentLoop:
    """
    The agent loop is the core processing engine.
    
    It:
    1. Receives messages from the bus
    2. Builds context with history, memory, skills
    3. Calls the LLM
    4. Executes tool calls
    5. Sends responses back
    """
    
    def __init__(
        self,
        bus: MessageBus,
        provider: LLMProvider,
        workspace: Path,
        model: str | None = None,
        max_iterations: int = 20,
        exec_config: "ExecToolConfig | None" = None,
        cron_service: "CronService | None" = None,
        restrict_to_workspace: bool = False,
        session_manager: SessionManager | None = None,
    ):
        from nanobot.config.schema import ExecToolConfig
        from nanobot.cron.service import CronService
        self.bus = bus
        self.provider = provider
        self.workspace = workspace
        self.model = model or provider.get_default_model()
        self.max_iterations = max_iterations
        self.exec_config = exec_config or ExecToolConfig()
        self.cron_service = cron_service
        self.restrict_to_workspace = restrict_to_workspace
        
        self.context = ContextBuilder(workspace)
        self.sessions = session_manager or SessionManager(workspace)
        self.tools = ToolRegistry()
        self.subagents = SubagentManager(
            provider=provider,
            workspace=workspace,
            bus=bus,
            model=self.model,
            exec_config=self.exec_config,
            restrict_to_workspace=restrict_to_workspace,
        )
        
        self._running = False
        # Message queue for mid-operation user input
        self._pending_messages: dict[str, list[str]] = {}  # session_key -> list of messages
        self._processing_sessions: set[str] = set()  # sessions currently being processed
        self._register_default_tools()
    
    def _register_default_tools(self) -> None:
        """Register the default set of tools."""
        # File tools (restrict to workspace if configured)
        allowed_dir = self.workspace if self.restrict_to_workspace else None
        self.tools.register(ReadFileTool(allowed_dir=allowed_dir))
        self.tools.register(WriteFileTool(allowed_dir=allowed_dir))
        self.tools.register(EditFileTool(allowed_dir=allowed_dir))
        self.tools.register(ListDirTool(allowed_dir=allowed_dir))
        
        # Shell tool
        self.tools.register(ExecTool(
            working_dir=str(self.workspace),
            timeout=self.exec_config.timeout,
            restrict_to_workspace=self.restrict_to_workspace,
        ))
        
        # Web tools
        self.tools.register(WebSearchTool())
        self.tools.register(WebFetchTool())
        
        # Message tool
        message_tool = MessageTool(send_callback=self.bus.publish_outbound)
        self.tools.register(message_tool)
        
        # Spawn tool (for subagents)
        spawn_tool = SpawnTool(manager=self.subagents)
        self.tools.register(spawn_tool)
        
        # Cron tool (for scheduling)
        if self.cron_service:
            self.tools.register(CronTool(self.cron_service))

        # Gateway restart tool
        self.tools.register(RestartGatewayTool())

        # IPython tool (stateful Python execution)
        # Using subprocess mode to avoid AsyncLibraryNotFoundError with Telegram
        self.tools.register(IPythonTool(
            working_dir=str(self.workspace),
            timeout=60,
            restrict_to_workspace=self.restrict_to_workspace,
            message_callback=self.bus.publish_outbound,
            mode="subprocess",  # Subprocess mode prevents async context corruption
        ))

        # Model management tools
        self.tools.register(ChangeModelTool(self))
        self.tools.register(ListModelsTool(agent=self))
        self.tools.register(TestModelTool(self))
        self.tools.register(AddModelTool())

        # Context management tools
        self.tools.register(ClearContextTool(self))
        self.tools.register(CompactContextTool(self))
    
    def _queue_message(self, session_key: str, message: str) -> None:
        """Queue a message for a session that's currently being processed."""
        if session_key not in self._pending_messages:
            self._pending_messages[session_key] = []
        self._pending_messages[session_key].append(message)
        logger.info(f"Queued message for session {session_key}: {message[:50]}...")
    
    def _get_and_clear_pending_messages(self, session_key: str) -> list[str]:
        """Get and clear pending messages for a session."""
        messages = self._pending_messages.get(session_key, [])
        if session_key in self._pending_messages:
            del self._pending_messages[session_key]
        return messages
    
    def _is_processing(self, session_key: str) -> bool:
        """Check if a session is currently being processed."""
        return session_key in self._processing_sessions
    
    async def run(self) -> None:
        """Run the agent loop, processing messages from the bus."""
        self._running = True
        logger.info("Agent loop started")
        
        while self._running:
            try:
                # Wait for next message
                msg = await asyncio.wait_for(
                    self.bus.consume_inbound(),
                    timeout=1.0
                )
                
                # Check if this session is already being processed
                session_key = msg.session_key
                if self._is_processing(session_key):
                    # Queue the message to be processed after current operation
                    self._queue_message(session_key, msg.content)
                    logger.info(f"Session {session_key} is busy, queued message")
                    continue
                
                # Process it
                try:
                    self._processing_sessions.add(session_key)
                    response = await self._process_message(msg)
                    if response:
                        await self.bus.publish_outbound(response)
                except Exception as e:
                    import traceback
                    logger.error(f"Error processing message: {e}")
                    logger.error(traceback.format_exc())
                    
                    # Try to fail job if possible
                    job_id = msg.metadata.get("job_id")
                    if job_id:
                        try:
                            await job_manager.fail_job(job_id, str(e))
                        except Exception as fail_error:
                            logger.warning(f"Failed to mark job {job_id} as failed: {fail_error}")
                    
                    # Send error response
                    await self.bus.publish_outbound(OutboundMessage(
                        channel=msg.channel,
                        chat_id=msg.chat_id,
                        content=f"Sorry, I encountered an error: {str(e)}"
                    ))

                finally:
                    # Always remove from processing set when done
                    self._processing_sessions.discard(session_key)
            except asyncio.TimeoutError:
                continue
    
    def stop(self) -> None:
        """Stop the agent loop."""
        self._running = False
        logger.info("Agent loop stopping")
    
    async def _process_message(self, msg: InboundMessage) -> OutboundMessage | None:
        """
        Process a single inbound message.
        
        Args:
            msg: The inbound message to process.
        
        Returns:
            The response message, or None if no response needed.
        """
        # Handle system messages (subagent announces)
        # The chat_id contains the original "channel:chat_id" to route back to
        if msg.channel == "system":
            return await self._process_system_message(msg)
        
        preview = msg.content[:80] + "..." if len(msg.content) > 80 else msg.content
        logger.info(f"Processing message from {msg.channel}:{msg.sender_id}: {preview}")
        
        # Get job_id from metadata if available
        job_id = msg.metadata.get("job_id")
        
        # Get or create session
        session = self.sessions.get_or_create(msg.session_key)
        
        # Update tool contexts
        message_tool = self.tools.get("message")
        if isinstance(message_tool, MessageTool):
            message_tool.set_context(msg.channel, msg.chat_id)
        
        spawn_tool = self.tools.get("spawn")
        if isinstance(spawn_tool, SpawnTool):
            spawn_tool.set_context(msg.channel, msg.chat_id)
        
        cron_tool = self.tools.get("cron")
        if isinstance(cron_tool, CronTool):
            cron_tool.set_context(msg.channel, msg.chat_id)
        
        ipython_tool = self.tools.get("ipython")
        if isinstance(ipython_tool, IPythonTool):
            ipython_tool.set_context(msg.channel, msg.chat_id)
        
        # Build initial messages (use get_history for LLM-formatted messages)
        messages = self.context.build_messages(
            history=session.get_history(),
            current_message=msg.content,
            media=msg.media if msg.media else None,
            channel=msg.channel,
            chat_id=msg.chat_id,
        )
        
        # Agent loop
        iteration = 0
        final_content = None
        llm_call_record = None
        
        while iteration < self.max_iterations:
            iteration += 1
            
            # Check for abort
            if job_id:
                job = await job_manager.get_job(job_id)
                if job and job.is_aborted:
                    logger.info(f"Job {job_id} was aborted, stopping processing")
                    return OutboundMessage(
                        channel=msg.channel,
                        chat_id=msg.chat_id,
                        content="🛑 Job aborted by user.",
                        metadata={"job_id": job_id, "aborted": True}
                    )
            
            # Track LLM call in job
            if job_id:
                job = await job_manager.get_job(job_id)
                if job:
                    if not llm_call_record:
                        llm_call_record = await job_manager.job_add_tool_call(
                            job_id, "llm_call", {"model": self.model, "iteration": iteration}
                        )
                        await hook_manager.emit("agent.tool.execute",
                            tool_name="llm_call",
                            tool_args=llm_call_record.arguments,
                            tool_id=llm_call_record.id,
                            channel=msg.channel,
                            chat_id=msg.chat_id,
                            status="start",
                            agent=self,
                            job_id=job_id
                        )
                        # Update timeline immediately to show thinking/LLM call is running
                        if job_id:
                            await hook_manager.emit("agent.timeline.update", job_id=job_id, channel=msg.channel, chat_id=msg.chat_id)
                    else:
                        # Update existing record for retry
                        llm_call_record.arguments["iteration"] = iteration
                        llm_call_record.arguments["retry"] = True
            
            # Call LLM
            response = await self.provider.chat(
                messages=messages,
                tools=self.tools.get_definitions(),
                model=self.model
            )

            # Capture thinking/reasoning content if available
            if response.thinking:
                logger.info(f"LLM thinking captured ({len(response.thinking)} chars)")
                await hook_manager.emit("agent.thinking",
                    channel=msg.channel,
                    chat_id=msg.chat_id,
                    content=response.thinking,
                    job_id=job_id
                )

            # Mark llm_call as SUCCESS (🟩) once LLM returns
            if job_id and llm_call_record:
                await job_manager.job_update_tool_call(job_id, llm_call_record.id, ToolCallStatus.SUCCESS)
                
                # Emit hook to update timeline
                await hook_manager.emit("agent.tool.execute",
                        tool_name="llm_call",
                        tool_args=llm_call_record.arguments,
                        tool_id=llm_call_record.id,
                        channel=msg.channel,
                        chat_id=msg.chat_id,
                        status="end",
                        agent=self,
                        job_id=job_id
                    )
            
            # Handle tool calls
            if response.has_tool_calls:
                # If LLM provided content along with tool calls, send it to user immediately
                if response.content and response.content.strip():
                    logger.info(f"LLM provided intermediate message: {response.content[:100]}...")
                    # Send the intermediate message via the bus
                    intermediate_msg = OutboundMessage(
                        channel=msg.channel,
                        chat_id=msg.chat_id,
                        content=response.content,
                        metadata={
                            "job_id": job_id,
                            "intermediate": True,
                        },
                    )
                    try:
                        # Emit hook BEFORE sending so plugin can prepare
                        await hook_manager.emit("agent.response.text",
                            channel=msg.channel,
                            chat_id=msg.chat_id,
                            content=response.content,
                            is_final=False,
                            job_id=job_id
                        )
                        await self.bus.publish_outbound(intermediate_msg)
                        logger.info("Intermediate message sent successfully")
                        
                        # CRITICAL: Persist intermediate message to session immediately
                        # This ensures context is not lost if gateway restarts
                        session.add_message("assistant", response.content, intermediate=True)
                        self.sessions.save(session)
                        logger.debug(f"Persisted intermediate message to session {msg.session_key}")
                    except Exception as e:
                        logger.error(f"Failed to send intermediate message: {e}")

                # Add assistant message with tool calls
                tool_call_dicts = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments)  # Must be JSON string
                        }
                    }
                    for tc in response.tool_calls
                ]
                messages = self.context.add_assistant_message(
                    messages, response.content, tool_call_dicts
                )
                
                # Execute tools with ability to inject user messages mid-operation
                for idx, tool_call in enumerate(response.tool_calls):
                    args_str = json.dumps(tool_call.arguments, ensure_ascii=False)
                    logger.info(f"Tool call: {tool_call.name}({args_str[:200]})")
                    # NEW: Emit hook for tool execution
                    await hook_manager.emit("agent.tool.execute",
                        tool_name=tool_call.name,
                        tool_args=tool_call.arguments,
                        tool_id=tool_call.id,
                        channel=msg.channel,
                        chat_id=msg.chat_id,
                        status="start",
                        agent=self,
                        job_id=job_id
                    )

                    result = await self.tools.execute(tool_call.name, tool_call.arguments)
                    
                    # NEW: Emit hook for tool completion
                    await hook_manager.emit("agent.tool.execute",
                        tool_name=tool_call.name,
                        tool_args=tool_call.arguments,
                        tool_id=tool_call.id,
                        channel=msg.channel,
                        chat_id=msg.chat_id,
                        status="end",
                        result=result,
                        agent=self,
                        job_id=job_id
                    )
                    messages = self.context.add_tool_result(
                        messages, tool_call.id, tool_call.name, result
                    )
                    
                    # For certain tools, send result immediately to user
                    if tool_call.name in ["restart_gateway"]:
                        await self.bus.publish_outbound(OutboundMessage(
                            channel=msg.channel,
                            chat_id=msg.chat_id,
                            content=result,
                            metadata={"job_id": job_id} if job_id else {}
                        ))
                    
                    # Check for queued user messages after each tool execution
                    # This allows users to provide additional context mid-operation
                    # First, poll the bus for new messages from this session
                    queue_size = self.bus.inbound.qsize()
                    logger.debug(f"DEBUG: Checking bus queue after tool {tool_call.name}, size={queue_size}")
                    polled_count = 0
                    while queue_size > 0:
                        try:
                            pending_msg = await asyncio.wait_for(self.bus.inbound.get(), timeout=0.1)
                            polled_count += 1
                            logger.debug(f"DEBUG: Polled message from bus for session {pending_msg.session_key}, current session: {msg.session_key}")
                            if pending_msg.session_key == msg.session_key:
                                self._queue_message(pending_msg.session_key, pending_msg.content)
                                logger.info(f"DEBUG: Queued message for session {pending_msg.session_key}: {pending_msg.content[:50]}...")
                            else:
                                # Put it back for later processing
                                await self.bus.inbound.put(pending_msg)
                                logger.debug(f"DEBUG: Message for different session, put back in queue")
                                break
                            queue_size = self.bus.inbound.qsize()
                        except asyncio.TimeoutError:
                            logger.debug(f"DEBUG: Timeout polling bus queue")
                            break
                    
                    if polled_count > 0:
                        logger.info(f"DEBUG: Polled {polled_count} messages from bus")
                    
                    new_messages = self._get_and_clear_pending_messages(msg.session_key)
                    logger.debug(f"DEBUG: Pending messages for session {msg.session_key}: {len(new_messages)}")
                    if new_messages:
                        logger.info(f"DEBUG: Injecting {len(new_messages)} new user message(s) mid-operation")
                        for i, new_msg_content in enumerate(new_messages):
                            logger.info(f"DEBUG: Injecting message {i+1}/{len(new_messages)}: {new_msg_content[:100]}...")
                            messages.append({"role": "user", "content": new_msg_content})
                            session.add_message("user", new_msg_content)
                        # Break to let outer loop make a new LLM call with the new messages
                        # This allows the LLM to respond to user input mid-operation
                        logger.info(f"DEBUG: Breaking tool loop to re-call LLM with {len(new_messages)} injected messages")
                        break
            else:
                # No tool calls, we're done
                final_content = response.content
                break
        
        if final_content is None:
            final_content = "I've completed processing but have no response to give."
        
        # Log response preview
        preview = final_content[:120] + "..." if len(final_content) > 120 else final_content
        logger.info(f"Response to {msg.channel}:{msg.sender_id}: {preview}")
        
        # Save to session
        session.add_message("user", msg.content)
        session.add_message("assistant", final_content)
        self.sessions.save(session)
        
        # Update job completion
        if job_id:
            await job_manager.complete_job(job_id, final_content)

        # NEW: Emit hook for text response (replaces timeline)
        await hook_manager.emit("agent.response.text",
            channel=msg.channel,
            chat_id=msg.chat_id,
            content=final_content,
            is_final=True
        )
        
        # Merge metadata: pass through original (e.g. Slack thread_ts) plus job info
        merged_metadata = dict(msg.metadata) if msg.metadata else {}
        merged_metadata.update({
            "job_id": job_id,
            "is_final": True
        })

        return OutboundMessage(
            channel=msg.channel,
            chat_id=msg.chat_id,
            content=final_content,
            metadata=merged_metadata,
        )
    
    async def _process_system_message(self, msg: InboundMessage) -> OutboundMessage | None:
        """
        Process a system message (e.g., subagent announce).
        
        The chat_id field contains "original_channel:original_chat_id" to route
        the response back to the correct destination.
        """
        logger.info(f"Processing system message from {msg.sender_id}")
        
        # Parse origin from chat_id (format: "channel:chat_id")
        if ":" in msg.chat_id:
            parts = msg.chat_id.split(":", 1)
            origin_channel = parts[0]
            origin_chat_id = parts[1]
        else:
            # Fallback
            origin_channel = "cli"
            origin_chat_id = msg.chat_id
        
        # Use the origin session for context
        session_key = f"{origin_channel}:{origin_chat_id}"
        session = self.sessions.get_or_create(session_key)
        
        # Update tool contexts
        message_tool = self.tools.get("message")
        if isinstance(message_tool, MessageTool):
            message_tool.set_context(origin_channel, origin_chat_id)
        
        spawn_tool = self.tools.get("spawn")
        if isinstance(spawn_tool, SpawnTool):
            spawn_tool.set_context(origin_channel, origin_chat_id)
        
        cron_tool = self.tools.get("cron")
        if isinstance(cron_tool, CronTool):
            cron_tool.set_context(origin_channel, origin_chat_id)
        
        ipython_tool = self.tools.get("ipython")
        if isinstance(ipython_tool, IPythonTool):
            ipython_tool.set_context(origin_channel, origin_chat_id)
        
        # Build messages with the announce content
        messages = self.context.build_messages(
            history=session.get_history(),
            current_message=msg.content,
            channel=origin_channel,
            chat_id=origin_chat_id,
        )
        
        # Agent loop (limited for announce handling)
        iteration = 0
        final_content = None
        
        while iteration < self.max_iterations:
            iteration += 1
            
            response = await self.provider.chat(
                messages=messages,
                tools=self.tools.get_definitions(),
                model=self.model
            )
            
            if response.has_tool_calls:
                tool_call_dicts = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments)
                        }
                    }
                    for tc in response.tool_calls
                ]
                messages = self.context.add_assistant_message(
                    messages, response.content, tool_call_dicts,
                    reasoning_content=response.reasoning_content,
                )
                
                for tool_call in response.tool_calls:
                    args_str = json.dumps(tool_call.arguments, ensure_ascii=False)
                    logger.info(f"Tool call: {tool_call.name}({args_str[:200]})")
                    result = await self.tools.execute(tool_call.name, tool_call.arguments)
                    messages = self.context.add_tool_result(
                        messages, tool_call.id, tool_call.name, result
                    )
            else:
                final_content = response.content
                break
        
        if final_content is None:
            final_content = "Background task completed."
        
        # Save to session (mark as system message in history)
        session.add_message("user", f"[System: {msg.sender_id}] {msg.content}")
        session.add_message("assistant", final_content)
        self.sessions.save(session)
        
        # NEW: Emit hook for text response (replaces timeline)
        await hook_manager.emit("agent.response.text",
            channel=msg.channel,
            chat_id=msg.chat_id,
            content=final_content,
            is_final=True
        )
        
        return OutboundMessage(
            channel=origin_channel,
            chat_id=origin_chat_id,
            content=final_content
        )
    
    async def process_direct(
        self,
        content: str,
        session_key: str = "cli:direct",
        channel: str = "cli",
        chat_id: str = "direct",
    ) -> str:
        """
        Process a message directly (for CLI or cron usage).
        
        Args:
            content: The message content.
            session_key: Session identifier.
            channel: Source channel (for context).
            chat_id: Source chat ID (for context).
        
        Returns:
            The agent's response.
        """
        msg = InboundMessage(
            channel=channel,
            sender_id="user",
            chat_id=chat_id,
            content=content
        )
        
        response = await self._process_message(msg)
        return response.content if response else ""

    async def execute_tool_directly(self, tool_name: str, arguments: dict[str, Any], channel: str, chat_id: str, job_id: str | None = None) -> str:
        """Execute a tool directly and return the result formatted for the user."""
        
        # Emit hook for tool execution
        await hook_manager.emit("agent.tool.execute",
            tool_name=tool_name,
            tool_args=arguments,
            channel=channel,
            chat_id=chat_id,
            status="start",
            agent=self,
            job_id=job_id
        )

        result = await self.tools.execute(tool_name, arguments)
        
        # Emit hook for tool completion
        await hook_manager.emit("agent.tool.execute",
            tool_name=tool_name,
            tool_args=arguments,
            channel=channel,
            chat_id=chat_id,
            status="end",
            result=result,
            agent=self,
            job_id=job_id
        )

        return result

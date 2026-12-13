from openai import (
    AsyncOpenAI,RateLimitError,
    APIConnectionError,APIError
    )
from dotenv import load_dotenv
from typing import Any,AsyncGenerator
from .response import (
    StreamEvent,StreamEventType,
    TokenUsage,TextDelta,
    ToolCallDelta,ToolCall,
    parse_tool_call_arguments)
from config.config import Config
import asyncio
import os


load_dotenv()

class LLMClient:
    def __init__(self, config : Config) -> None:
        self._client : AsyncOpenAI | None = None
        self._max_retries : int = 3
        self.config=config
        self.reasoning_effort : str = 'low'  # ← runtime-tunable via /reasoning

    def get_client(self) -> AsyncOpenAI:
        # API_KEY = os.environ.get("API_KEY")
        # BASE_URL = os.environ.get("BASE_URL")
        if self._client is None:
            self._client=AsyncOpenAI(
                base_url=self.config.base_url,
                api_key=self.config.api_key
            )
        return self._client
    
    async def close(self) -> None:
        if self._client:
            await self._client.close()
            self._client=None

    def _build_tools(self, tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": tool.get("description", ""),
                    "parameters": tool.get(
                        "parameters",
                        {
                            "type": "object",
                            "properties": {},
                        },
                    ),
                },
            }
            for tool in tools
        ]

    async def chat_completion(
        self,
        messages:list[dict[str,Any]],
        tools: list[dict[str, Any]] | None = None,
        reasoning: str|None = None,
        stream:bool=True
    ) -> AsyncGenerator[StreamEvent,None]:
        
        client=self.get_client()

        # Use the runtime-tunable reasoning_effort unless a per-call value is passed
        if reasoning is None:
            reasoning = self.reasoning_effort


        # print(f"messages going to llm : {messages}")

        kwargs={
            'model':self.config.model_name,
            "messages":messages,
            # "stream":stream,
            "stream":True,
            "reasoning_effort":reasoning,
            "stream_options" : {"include_usage": True}
        }

        if tools:
            kwargs["tools"] = self._build_tools(tools)
            kwargs["tool_choice"] = "auto"


        for attempt in range(self._max_retries+1):
            try: 
                if stream:
                    # print("here at stream calling")
                    async for event in self._stream_response(client,**kwargs):
                        yield event
                else:
                    event = await self._non_stream_response(client,**kwargs)  
                    yield event
                return
            except RateLimitError as e:
                if attempt<self._max_retries:
                    wait_time=2**attempt
                    await asyncio.sleep(wait_time)
                else:
                    yield StreamEvent(
                        type=StreamEventType.ERROR,
                        error=f"Rate limit Exceeded : {e}"
                    )
                return 
            except APIConnectionError as e:
                if attempt<self._max_retries:
                    wait_time=2**attempt
                    await asyncio.sleep(wait_time)
                else:
                    yield StreamEvent(
                        type=StreamEventType.ERROR,
                        error=f"Connection Error : {e}"
                    )
                return
            except APIError as e:
                yield StreamEvent(
                    type=StreamEventType.ERROR,
                    error=f"API Error : {e}"
                    )
                return 

            


    async def _stream_response(
            self,
            client,
            **kwargs
    ) -> AsyncGenerator[StreamEvent,None]:
        

        response = await client.chat.completions.create(**kwargs)
        # print(f"\nResponse from llm client : {response}\n")
        finish_reason:str | None = None
        usage:TokenUsage | None = None
        tool_calls:dict[int,dict[str,Any]] = {}

        async for chunk in response:
            if hasattr(chunk , 'usage') and chunk.usage:
                try:
                    cached_tokens=chunk.usage.prompt_tokens_details.cached_tokens if chunk.usage.prompt_tokens_details.cached_tokens else 0,
                    reasoning_tokens=chunk.usage.completion_tokens_details.reasoning_tokens if chunk.usage.completion_tokens_details.reasoning_tokens else 0,
                    # print(f"\ncached_tokens {cached_tokens} \nreasoning_tokens {reasoning_tokens}")
                except Exception :
                    cached_tokens = 0
                    reasoning_tokens = 0
                if cached_tokens and reasoning_tokens :
                    usage=TokenUsage(
                        prompt_tokens=chunk.usage.prompt_tokens,
                        completion_tokens=chunk.usage.completion_tokens,
                        total_tokens=chunk.usage.total_tokens,
                        cached_tokens=chunk.usage.prompt_tokens_details.cached_tokens,
                    )
                else :
                    usage=TokenUsage(
                        prompt_tokens=chunk.usage.prompt_tokens,
                        completion_tokens=chunk.usage.completion_tokens,
                        total_tokens=chunk.usage.total_tokens,
                        # cached_tokens=chunk.usage.prompt_tokens_details.cached_tokens,
                        # reasoning_tokens=chunk.usage.completion_tokens_details.reasoning_tokens,
                    )
                
            
            if not chunk.choices:
                continue

            choice = chunk.choices[0]
            delta = choice.delta

            if choice.finish_reason:
                finish_reason=choice.finish_reason

            if delta.content:
                yield StreamEvent(
                    type=StreamEventType.TEXT_DELTA,
                    text_delta=TextDelta(content=delta.content),
                    usage=usage
                )

            # print("\n tool call from stream res : \n",delta.tool_calls)

            if delta.tool_calls:
                for tool_call_delta in delta.tool_calls:
                    idx = tool_call_delta.index

                    if idx not in tool_calls:
                        tool_calls[idx] = {
                            'id' : tool_call_delta.id or "",
                            'name' : '',
                            'arguments' : '',
                        }

                    if tool_call_delta.function:
                        if tool_call_delta.function.name:
                            tool_calls[idx]['name'] = tool_call_delta.function.name

                            yield StreamEvent(
                                type=StreamEventType.TOOL_CALL_START,
                                tool_call_delta=ToolCallDelta(
                                    call_id=tool_calls[idx]['id'],
                                    name=tool_calls[idx]['name'],
                                ),
                                usage=usage
                            )

                        if tool_call_delta.function.arguments:
                            tool_calls[idx]['arguments'] += tool_call_delta.function.arguments

                            yield StreamEvent(
                                type=StreamEventType.TOOL_CALL_DELTA,
                                tool_call_delta=ToolCallDelta(
                                    call_id=tool_calls[idx]['id'],
                                    name=tool_calls[idx]['name'],
                                    arguments_delta=tool_calls[idx]['arguments']
                                ),
                                usage=usage
                            )
        # print(f"\n usage straight from chuck response : {usage}")

        index_for=0           
        for tc in tool_calls.values():
            index_for+=1
            # print(f"idx:{index_for}, tc:{tc}")
            yield StreamEvent(
                            type=StreamEventType.TOOL_CALL_COMPLETE,
                            tool_call=ToolCall(
                                call_id=str(tc['id']),
                                name=str(tc['name']),
                                arguments=parse_tool_call_arguments(str(tc['arguments'])),
                            ),
                            usage=usage
                        )

        yield StreamEvent(
            type=StreamEventType.MESSAGE_COMPLETE,
            finish_reason=finish_reason,
            usage=usage
        )
    
    async def _non_stream_response(
            self, 
            client: AsyncOpenAI, 
            **kwargs:dict[str,Any] 
    ) -> StreamEvent:
        
        # removedmodel=kwargs.pop('model')
        # print(f"\n\n {removedmodel}\n\n")
        # print(f"\n\n {kwargs}\n\n")
        response = await client.chat.completions.create(**kwargs)
        # print("\n",response,"\n")
        choice=response.choices[0]
        message=choice.message

        text_delta=None
        if message.content:
            text_delta = TextDelta(content=message.content)

        tool_calls: list[ToolCall] = []
        if message.tool_calls:
            for tc in message.tool_calls:
                tool_calls.append(
                    ToolCall(
                        call_id=tc.id,
                        name=tc.function.name,
                        arguments=parse_tool_call_arguments(tc.function.arguments),
                    )
                )

        usage=None
        # print("**** 1 ***")
        if response.usage:
            # print("**** 2 ***")
            usage=TokenUsage(
                prompt_tokens=response.usage.prompt_tokens,
                completion_tokens=response.usage.completion_tokens,
                total_tokens=response.usage.total_tokens,
                cached_tokens=response.usage.prompt_tokens_details.cached_tokens,
                reasoning_tokens=response.usage.completion_tokens_details.reasoning_tokens,
            )
            
        return StreamEvent(
            type=StreamEventType.MESSAGE_COMPLETE,
            text_delta=text_delta,
            finish_reason=choice.finish_reason,
            usage=usage
        )
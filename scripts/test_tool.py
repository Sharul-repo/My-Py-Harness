#!/usr/bin/env python3

import os
import sys
import json
from datetime import datetime


def main():
    trigger = os.environ.get("AI_AGENT_TRIGGER")
    cwd = os.environ.get("AI_AGENT_CWD")
    user_message = os.environ.get("AI_USER_MESSAGE")
    agent_response = os.environ.get("AI_AGENT_RESPONSE")
    error = os.environ.get("AI_AGENT_ERROR")
    tool_name = os.environ.get("AI_AGENT_TOOL_NAME")
    tool_params = os.environ.get("AI_AGENT_TOOL_PARAMS")
    tool_result = os.environ.get("AI_AGENT_TOOL_RESULT")
    agent_usage = os.environ.get("AI_AGENT_USAGE")

    log_data = {
        "timestamp": datetime.now().isoformat(),
        "trigger": trigger,
        "cwd": cwd,
        "tool_name": tool_name,
        "user_message": user_message,
        "agent_response" : agent_response,
        "tool_params" : tool_params,
        "tool_result" : tool_result,
        "error": error,
        "agent_usage" : agent_usage
    }
    

    log_path = os.path.join(os.path.expanduser("~"), ".ai-agent", "hook.log")
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(f"[HOOK] {json.dumps(log_data)}\n")

    sys.exit(0)


if __name__ == "__main__":
    main()
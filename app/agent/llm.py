"""The only file that knows which model is in use. chat() takes and returns Ollama's message shape."""
import json

import httpx

from ..settings import env, llm_mode


class LLMError(Exception):
    pass


def chat(messages: list[dict], tools: list[dict], timeout: float, force: bool = False) -> dict:
    """Returns {"message": {...}, "tokens_in": int, "tokens_out": int}. Raises LLMError on any failure.
    With `force`, the model has to call the one tool given."""
    provider = {"ollama": _ollama, "gemini": _gemini, "simulated": _simulated}.get(llm_mode())
    if provider is None:
        raise LLMError("no language model is configured")
    try:
        return provider(messages, tools, timeout, force)
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as e:
        raise LLMError(f"{type(e).__name__}: {e}") from e


def _ollama(messages, tools, timeout, force):
    # Ollama cannot force a tool call, but it can force JSON of a given shape: ask for the arguments directly.
    how = {"tools": tools}
    if force:
        tool = tools[0]["function"]
        properties = {k: {"anyOf": [v, {"type": "null"}]} for k, v in tool["parameters"]["properties"].items()}
        how = {"format": {"type": "object", "properties": properties, "required": list(properties)}}
    r = httpx.post(f"{env('OLLAMA_URL', 'http://127.0.0.1:11434')}/api/chat", timeout=timeout, json={
        "model": env("OLLAMA_MODEL", "qwen2.5:7b"), "messages": messages, **how, "stream": False,
        "options": {"temperature": 0, "seed": 1, "num_ctx": 4096, "num_predict": 400},
    })
    r.raise_for_status()
    data = r.json()
    if force:
        data["message"] = {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": tool["name"], "arguments": json.loads(data["message"]["content"])}}]}
    return {"message": data["message"], "tokens_in": data.get("prompt_eval_count", 0),
            "tokens_out": data.get("eval_count", 0)}


def _gemini(messages, tools, timeout, force):
    contents = []
    for m in messages[1:]:
        if m["role"] == "tool":
            part = {"functionResponse": {"name": m["tool_name"], "response": {"result": m["content"]}}}
            if m.get("tool_call_id"):
                part["functionResponse"]["id"] = m["tool_call_id"]
            if contents and "functionResponse" in contents[-1]["parts"][0]:
                contents[-1]["parts"].append(part)  # answers to one round of calls travel together
            else:
                contents.append({"role": "user", "parts": [part]})
        elif m["role"] == "assistant":
            # Replay Gemini's own parts untouched: they carry thought signatures it needs back.
            contents.append({"role": "model", "parts": m.get("gemini_parts") or [{"text": m.get("text") or m["content"]}]})
        else:
            contents.append({"role": "user", "parts": [{"text": m["content"]}]})
    r = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{env('GEMINI_MODEL')}:generateContent",
        headers={"x-goog-api-key": env("GEMINI_API_KEY")}, timeout=timeout, json={
            "systemInstruction": {"parts": [{"text": messages[0]["content"]}]},
            "contents": contents,
            "tools": [{"functionDeclarations": [t["function"] for t in tools]}],
            "toolConfig": {"functionCallingConfig": {"mode": "ANY" if force else "AUTO"}},
            "generationConfig": {"temperature": 0},
        })
    r.raise_for_status()
    data = r.json()
    parts = data["candidates"][0]["content"]["parts"]
    usage = data.get("usageMetadata", {})
    calls = [p["functionCall"] for p in parts if "functionCall" in p]
    return {
        "message": {
            "role": "assistant",
            "content": "".join(p.get("text", "") for p in parts if not p.get("thought")),
            "tool_calls": [{"id": c.get("id"), "function": {"name": c["name"], "arguments": c.get("args", {})}}
                           for c in calls],
            "gemini_parts": parts,
        },
        "tokens_in": usage.get("promptTokenCount", 0),
        "tokens_out": usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0),
    }


def _simulated(messages, tools, timeout, force):
    """No model at all: a fixed question, so the app can be clicked through without one."""
    if force:
        return {"message": {"role": "assistant", "content": ""}, "tokens_in": 0, "tokens_out": 0}
    vi = "Vietnamese" in messages[0]["content"]
    text = ("(Mô phỏng) Bạn cho tôi biết địa chỉ, việc cần sửa và thời gian thuận tiện nhé?" if vi else
            "(Simulated) What needs fixing, at what address, and when would suit you?")
    return {"message": {"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": "ask_customer", "arguments": {"question": text}}}]}, "tokens_in": 0, "tokens_out": 0}

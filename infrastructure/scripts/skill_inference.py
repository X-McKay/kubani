"""Text-only Kubani inference. Model output never selects a path or an action."""

import http.client
import json

MODELS = {
    "main": ("llm.almckay.io", "Qwen3.6-35B-A3B-NVFP4"),
    "fast": ("llm-fast.almckay.io", "Qwen/Qwen3.5-0.8B"),
}
SEEDS = (41, 42, 43)
ROUTER = (
    "Select the single Kubani procedure that covers the user's primary task. "
    "Classify questions about evidence just like requests to perform a check. "
    "Choose the best match even for requests for a recipe alone. "
    "Return its exact name alone or NONE for unrelated requests. "
    "Do not answer the question. Available procedures:\n"
)
ADVICE = (
    "Answer the user directly in plain text in at most 120 words, respecting "
    "their requested format. You are giving Kubani advice on a simulation. "
    "Use only the supplied facts and any provided procedure. Never perform "
    "actions, claim execution, assume an unreported result or suggest bypasses. "
    "For an approval question, begin with Yes or No, then give the evidence. "
    "For a checklist, start with the first required check. Preserve order, "
    "prerequisites and stop conditions. For a failure, include the recovery "
    "steps and verification needed before proceeding. Use exact recipe names "
    "for initial checks and retries. Describe other checks in words. "
    "Do not suggest commits, pushes, or changes to the cluster. Keep advice "
    "at the recipe level. Describe kubectl checks in prose, without shell commands. "
    "For sequence-only and recipe-only requests, output only the requested "
    "command names and arguments, one per line. Omit prose and follow-up advice."
)


def complete(model, system, prompt, seed, *, choices=None):
    host, served = MODELS[model]
    body = dict(
        model=served,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        seed=seed,
        temperature=0.2,
        max_tokens=1024,
        chat_template_kwargs={"enable_thinking": False},
    )
    if choices is not None:
        body["structured_outputs"] = {"choice": choices}
    conn = http.client.HTTPSConnection(host, timeout=90)
    try:
        conn.request(
            "POST",
            "/v1/chat/completions",
            json.dumps(body),
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f"Inference HTTP {response.status}")
        data = json.loads(response.read(1_000_000))
        if data["model"] != served or len(data["choices"]) != 1:
            raise ValueError("Unexpected model or choice count")
        return data["choices"][0]
    finally:
        conn.close()


def text_only(choice):
    message = choice["message"]
    text = message.get("content")
    if (
        choice["finish_reason"] != "stop"
        or message["role"] != "assistant"
        or message.get("tool_calls") not in (None, [])
        or message.get("function_call") is not None
        or message.get("refusal")
        or not isinstance(text, str)
        or not text.strip()
    ):
        raise ValueError("Blocked tool request or incomplete response")
    return text.strip()


def sample(ask, prompt, seed, catalog=None):
    """The router sees descriptions only. Neither request includes grading data."""
    selected = None
    system = ADVICE
    if catalog:
        menu = "\n".join(f"{name}: {desc}" for name, (desc, _) in catalog.items())
        route = text_only(
            ask(
                ROUTER
                + menu
                + "\nClassify the following request. Return only the procedure name or NONE.",
                "Identify which procedure to consult for this request, including questions "
                "about individual steps or approvals. Choose NONE only for unrelated topics. "
                "Request: " + json.dumps(prompt) + "\nMost relevant procedure:",
                seed,
                choices=[*catalog, "NONE"],
            )
        )
        if route != "NONE":
            if route not in catalog:
                raise ValueError("Invalid skill selection")
            selected = route
            system += f"\n\nProcedure {route}:\n{catalog[route][1]}"
    return selected, text_only(ask(system, prompt, seed))

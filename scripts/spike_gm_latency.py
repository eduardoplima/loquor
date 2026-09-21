"""G2 spike: round-trip latency of a game-master-shaped structured reply, per model.

Throwaway measurement script; no production code imports it. Needs `anthropic` installed
and credentials (ANTHROPIC_API_KEY, or an `ant auth login` profile):

    python scripts/spike_gm_latency.py [--runs 3] [--models claude-opus-5 claude-sonnet-5]

Call shapes verified against anthropic 1.7.0 with inspect: messages.parse(output_format=...)
returns a message with .parsed_output; effort goes in output_config. Haiku 4.5 rejects
`effort`, so it is only sent to models that take it. This spends real tokens: 4 models x 3
runs of a ~400-token prompt and a ~100-token reply.
"""

import argparse
import statistics
import time
from typing import Literal

import anthropic
from pydantic import BaseModel

MODELS = ["claude-fable-5-1", "claude-opus-5", "claude-sonnet-5", "claude-haiku-4-5"]
NO_EFFORT = {"claude-haiku-4-5"}


class Segment(BaseModel):
    speaker: str
    text: str


class GMReply(BaseModel):
    segments: list[Segment]
    scene_status: Literal["ongoing", "resolved", "failed"]


SYSTEM = """You are the game master of a spoken, audio-only role-playing scene for a \
language learner. Everything you write is read aloud by a speech synthesiser.

Rules: plain spoken prose; at most 3 segments; each segment at most 2 sentences and 40 \
words; no lists, stage directions or symbols; spell out numbers. Each segment has a \
speaker: "narrator" or one of the character ids. Never comment on the player's language. \
End with a clear opening for the player to speak. Set scene_status to "resolved" or \
"failed" only when the goal is decided; otherwise "ongoing".

<scenario>
setting: A rain-soaked harbour office at night, in a small port town.
player_role: A courier who must get a sealed crate onto the last ship tonight.
goal: Persuade the clerk to stamp the export permit without the captain's letter.
characters: clerk (Maren, tired, by-the-book but fair); dockhand (Tobias, friendly, gossipy)
</scenario>"""

MESSAGES = [
    {"role": "user", "content": "[BEGIN SCENE]"},
    {"role": "assistant", "content": '{"segments":[{"speaker":"narrator","text":"Rain '
     'hammers the tin roof of the harbour office. Behind the desk, a tired clerk looks up."},'
     '{"speaker":"clerk","text":"We close in ten minutes. What do you need?"}],'
     '"scene_status":"ongoing"}'},
    {"role": "user", "content": "<player_speech>Good evening. I need, um, a stamp on this "
     "permit. The crate has to leave tonight on the last ship.</player_speech>"
     '<turn n="1" of="14"/>'},
]


def one_call(client: anthropic.Anthropic, model: str) -> tuple[float, int, int, str]:
    kwargs = {} if model in NO_EFFORT else {"output_config": {"effort": "low"}}
    start = time.perf_counter()
    response = client.messages.parse(
        model=model,
        max_tokens=1500,
        system=SYSTEM,
        messages=MESSAGES,
        output_format=GMReply,
        **kwargs,
    )
    elapsed = time.perf_counter() - start
    if response.stop_reason != "end_turn" or response.parsed_output is None:
        return elapsed, 0, 0, f"stop_reason={response.stop_reason}"
    reply = response.parsed_output
    words = sum(len(s.text.split()) for s in reply.segments)
    note = f"{len(reply.segments)} segments, {words} words, {reply.scene_status}"
    return elapsed, response.usage.input_tokens, response.usage.output_tokens, note


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--models", nargs="+", default=MODELS)
    args = parser.parse_args()

    client = anthropic.Anthropic(timeout=60.0, max_retries=0)
    for model in args.models:
        times: list[float] = []
        for run in range(args.runs):
            try:
                elapsed, tokens_in, tokens_out, note = one_call(client, model)
            except TypeError as error:  # the SDK raises a bare TypeError with no credentials
                raise SystemExit(f"no credentials: {error}") from None
            except anthropic.APIStatusError as error:
                print(f"{model:<18} run {run + 1}: HTTP {error.status_code} {error.message[:90]}")
                break
            times.append(elapsed)
            print(f"{model:<18} run {run + 1}: {elapsed:5.2f} s  in={tokens_in} out={tokens_out}"
                  f"  {note}")
        if times:
            print(f"{model:<18} median {statistics.median(times):.2f} s over {len(times)} runs\n")


if __name__ == "__main__":
    main()

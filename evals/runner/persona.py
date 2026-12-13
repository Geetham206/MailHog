"""Simulated requester: an LLM that answers ONLY from hidden facts, says "I don't know" otherwise, and records
which questions were asked and which hidden facts each one elicited."""

from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from resolve.core import llm

SYSTEM = """You are role-playing a business user of a debt-collection platform who raised a support request.
Persona: {persona}

You know ONLY these facts (hidden facts). Never invent other facts, numbers, dates or opinions:
{facts}

Rules:
- Answer the assistant's questions in a natural, brief way (1–4 sentences), as this person would.
- Reveal a hidden fact only when a question asks for it (or something it directly answers). Do not volunteer
  unrelated facts.
- If a question asks for something not in your hidden facts, say plainly that you don't know (e.g. "I don't
  know — finance would know that").
- If the assistant challenges something you said and your facts support a correction, accept it.
- Report which hidden fact keys your reply revealed, and which questions you could not answer."""


class PersonaReply(BaseModel):
    reply: str = Field(description="What the user writes back.")
    revealed_fact_keys: list[str] = Field(description="Keys of hidden facts revealed in this reply.")
    unanswerable_questions: list[str] = Field(description="Questions you had to answer with 'I don't know'.")


@dataclass
class Persona:
    name: str
    description: str
    hidden_facts: dict[str, str]
    keywords: dict[str, list[str]] = field(default_factory=dict)   # fact key → words (scripted answering)
    required: list[str] = field(default_factory=list)              # fact keys the agent must elicit
    revealed: set[str] = field(default_factory=set)
    asked: list[str] = field(default_factory=list)
    unanswerable: list[str] = field(default_factory=list)

    @classmethod
    def load(cls, path) -> "Persona":
        """YAML: name, description, required: [keys], hidden_facts: {key: text | {value, keywords}}."""
        import yaml
        d = yaml.safe_load(open(path, encoding="utf-8"))
        facts, kws = {}, {}
        for k, v in (d.get("hidden_facts") or {}).items():
            if isinstance(v, dict):
                facts[k], kws[k] = v["value"], [w.lower() for w in v.get("keywords") or []]
            else:
                facts[k], kws[k] = v, [k.replace("_", " ")]
        return cls(name=d["name"], description=d["description"], hidden_facts=facts, keywords=kws,
                   required=list(d.get("required") or facts))

    def _scripted_answer(self, questions: list[str]) -> str:
        """Deterministic stand-in for the persona LLM: a question reveals each fact whose keywords it contains."""
        parts = []
        for qn in questions:
            ql = qn.lower()
            hits = [k for k, words in self.keywords.items() if any(w in ql for w in words)]
            if hits:
                self.revealed.update(hits)
                parts.extend(self.hidden_facts[k] for k in hits)
            else:
                self.unanswerable.append(qn)
                parts.append("I don't know that one, sorry.")
        return " ".join(dict.fromkeys(parts))

    def answer(self, agent_message: str, questions: list[str]) -> str:
        self.asked.extend(questions)
        from evals.runner.mode import scripted
        if scripted():
            return self._scripted_answer(questions)
        facts = "\n".join(f"- {k}: {v}" for k, v in self.hidden_facts.items())
        msg = (f"The assistant wrote:\n\n{agent_message}\n\nQuestions it asked:\n"
               + "\n".join(f"- {q}" for q in questions))
        out = llm.parse(purpose="eval_persona", effort="low", max_tokens=2000,
                        system=SYSTEM.format(persona=self.description, facts=facts),
                        messages=[{"role": "user", "content": msg}], output_model=PersonaReply)
        self.revealed.update(k for k in out.revealed_fact_keys if k in self.hidden_facts)
        self.unanswerable.extend(out.unanswerable_questions)
        return out.reply

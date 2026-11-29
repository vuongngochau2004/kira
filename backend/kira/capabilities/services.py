"""What the application hands to each plugin factory listed in ``AGENT_PLUGINS``."""

from dataclasses import dataclass

from kira.capabilities.knowledge.answer import AnswerQuestion
from kira.config import Settings


@dataclass(frozen=True)
class Services:
    settings: Settings
    answer: AnswerQuestion

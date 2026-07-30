from .baselines import ChainOfThought, Direct, SelfConsistency
from .base import ReasoningMethod
from .vanilla_debate import VanillaMultiAgentDebate

__all__ = [
    "ReasoningMethod",
    "Direct",
    "ChainOfThought",
    "SelfConsistency",
    "VanillaMultiAgentDebate",
]

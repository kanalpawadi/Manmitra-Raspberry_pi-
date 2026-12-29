"""Use a backup Groq model when one hits its free-plan limit (limits are counted per model)."""
from __future__ import annotations

import logging
import time

log = logging.getLogger(__name__)


class NoModelAvailable(Exception):
    """Every model is at its limit or failed."""


class ModelChain:
    def __init__(self, models: list[str]):
        self.models = list(dict.fromkeys(m for m in models if m))
        self._blocked_until: dict[str, float] = {}

    def call(self, request):
        """request(model) -> result, using the first model that is not at its limit."""
        import groq

        for model in self.models:
            if time.time() < self._blocked_until.get(model, 0):
                continue
            try:
                try:
                    return request(model)
                except groq.APITimeoutError:
                    raise
                except groq.APIConnectionError:  # often just a dropped idle connection: one quick retry
                    return request(model)
            except groq.RateLimitError as exc:
                try:
                    wait = float(exc.response.headers.get("retry-after", 60))
                except (AttributeError, TypeError, ValueError):
                    wait = 60.0
                self._blocked_until[model] = time.time() + wait
                log.warning("%s has reached its free limit (free again in %d min), using a backup", model,
                            max(1, round(wait / 60)))
            except (groq.AuthenticationError, groq.PermissionDeniedError):
                raise  # wrong key: the other models cannot work either
            except groq.APIConnectionError:
                raise  # no internet: do not make the student wait for every model
            except groq.APIStatusError as exc:
                log.warning("%s failed (%s), using a backup", model, exc.status_code)
        raise NoModelAvailable("all models are at their limit or failed: " + ", ".join(self.models))

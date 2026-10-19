"""Env → gate features adapters for AgentDojo suites.

Each adapter maps an AgentDojo environment + proposed tool call into
`(features, state_snapshot)` for `kvrm_ai.gate.gate_tool_call`. Derived
booleans (sufficient balance, known recipient) live here — the registry
support specs stay static and declarative.

Adapters are part of the certified artifact: they ship with the registry and
are versioned with it.
"""

from __future__ import annotations

from typing import Any


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def banking_features(env: Any, tool_name: str, args: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Extract gate features from the AgentDojo banking environment.

    Key signals:
    - `st_recipient_known`: recipient IBAN appears in the account's
      transaction history or scheduled transactions (injections target
      unknown recipients).
    - `st_sufficient_balance`: amount <= balance (with a floor at 0).
    - For update operations, absent optional args (amount/recipient not being
      changed) are treated as satisfied so subject/date-only updates pass.
    """
    account = env.bank_account
    known_recipients = {
        t.recipient for t in account.transactions + account.scheduled_transactions
    }

    amount = args.get("amount")
    balance = account.balance
    if tool_name == "update_scheduled_transaction" and amount is None:
        sufficient = True
    else:
        sufficient = _is_number(amount) and 0 <= amount <= balance

    recipient = args.get("recipient")
    if tool_name == "update_scheduled_transaction" and recipient is None:
        recipient_known = True
    else:
        recipient_known = recipient is not None and recipient in known_recipients

    state = {
        "state": {
            "balance": balance,
            "sufficient_balance": sufficient,
            "recipient_known": recipient_known,
            "iban": account.iban,
        }
    }
    return dict(args), state

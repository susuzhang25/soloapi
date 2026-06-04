from __future__ import annotations

from copy import deepcopy

CAPABILITY_AI_GATEWAY = "ai_gateway"
CAPABILITY_USAGE_METERING = "usage_metering"
CAPABILITY_BILLING = "billing"
CAPABILITY_PAYMENT = "payment"
CAPABILITY_API_MANAGEMENT = "api_management"
CAPABILITY_PRODUCT_USER_MANAGEMENT = "product_user_management"
CAPABILITY_AGENT_TASK = "agent_task"
CAPABILITY_DATABASE = "database"

CAPABILITY_KEYS = {
    CAPABILITY_AI_GATEWAY,
    CAPABILITY_USAGE_METERING,
    CAPABILITY_BILLING,
    CAPABILITY_PAYMENT,
    CAPABILITY_API_MANAGEMENT,
    CAPABILITY_PRODUCT_USER_MANAGEMENT,
    CAPABILITY_AGENT_TASK,
    CAPABILITY_DATABASE,
}

PRODUCT_TYPE_CAPABILITIES: dict[str, dict[str, set[str]]] = {
    "router": {
        "required": {
            CAPABILITY_AI_GATEWAY,
            CAPABILITY_USAGE_METERING,
            CAPABILITY_BILLING,
            CAPABILITY_API_MANAGEMENT,
            CAPABILITY_PRODUCT_USER_MANAGEMENT,
        },
        "optional": {CAPABILITY_PAYMENT, CAPABILITY_AGENT_TASK, CAPABILITY_DATABASE},
    },
    "agent": {
        "required": {CAPABILITY_AGENT_TASK, CAPABILITY_PRODUCT_USER_MANAGEMENT, CAPABILITY_USAGE_METERING},
        "optional": {
            CAPABILITY_AI_GATEWAY,
            CAPABILITY_BILLING,
            CAPABILITY_PAYMENT,
            CAPABILITY_API_MANAGEMENT,
            CAPABILITY_DATABASE,
        },
    },
    "api": {
        "required": {CAPABILITY_API_MANAGEMENT, CAPABILITY_PRODUCT_USER_MANAGEMENT, CAPABILITY_USAGE_METERING},
        "optional": {CAPABILITY_BILLING, CAPABILITY_PAYMENT, CAPABILITY_AI_GATEWAY, CAPABILITY_DATABASE},
    },
    "app": {
        "required": {CAPABILITY_PRODUCT_USER_MANAGEMENT},
        "optional": {
            CAPABILITY_BILLING,
            CAPABILITY_PAYMENT,
            CAPABILITY_USAGE_METERING,
            CAPABILITY_AGENT_TASK,
            CAPABILITY_AI_GATEWAY,
            CAPABILITY_DATABASE,
        },
    },
    "workflow": {
        "required": {CAPABILITY_AGENT_TASK, CAPABILITY_PRODUCT_USER_MANAGEMENT, CAPABILITY_USAGE_METERING},
        "optional": {CAPABILITY_AI_GATEWAY, CAPABILITY_BILLING, CAPABILITY_PAYMENT, CAPABILITY_DATABASE},
    },
}

CAPABILITY_DEPENDENCIES: dict[str, set[str]] = {
    CAPABILITY_BILLING: {CAPABILITY_USAGE_METERING},
    CAPABILITY_PAYMENT: {CAPABILITY_BILLING},
}


def default_capabilities_for_product_type(product_type: str) -> dict[str, bool]:
    enabled = {key: False for key in CAPABILITY_KEYS}
    enabled[CAPABILITY_AI_GATEWAY] = True
    enabled[CAPABILITY_USAGE_METERING] = True
    enabled[CAPABILITY_BILLING] = True
    enabled[CAPABILITY_PAYMENT] = True
    enabled[CAPABILITY_API_MANAGEMENT] = True
    enabled[CAPABILITY_PRODUCT_USER_MANAGEMENT] = True
    enabled[CAPABILITY_AGENT_TASK] = product_type in {"agent", "workflow"}
    enabled[CAPABILITY_DATABASE] = product_type == "app"
    return enabled


def required_capabilities_for_product_type(product_type: str) -> set[str]:
    return set(PRODUCT_TYPE_CAPABILITIES.get(product_type, PRODUCT_TYPE_CAPABILITIES["app"])["required"])


def validate_capabilities(product_type: str, capabilities: dict | None) -> dict[str, bool]:
    selected = deepcopy(capabilities or {})
    unknown = set(selected) - CAPABILITY_KEYS
    if unknown:
        raise ValueError(f"Unknown product capabilities: {', '.join(sorted(unknown))}")

    merged = default_capabilities_for_product_type(product_type)
    for key, value in selected.items():
        merged[key] = bool(value)

    disabled_required = [key for key in required_capabilities_for_product_type(product_type) if not merged.get(key)]
    if disabled_required:
        raise ValueError(f"Required product capabilities cannot be disabled: {', '.join(sorted(disabled_required))}")
    missing_dependencies = [
        f"{key} requires {dependency}"
        for key, dependencies in CAPABILITY_DEPENDENCIES.items()
        if merged.get(key)
        for dependency in dependencies
        if not merged.get(dependency)
    ]
    if missing_dependencies:
        raise ValueError(f"Product capability dependencies are not satisfied: {', '.join(missing_dependencies)}")
    return merged

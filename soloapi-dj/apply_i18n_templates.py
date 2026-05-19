"""
One-shot script: add {% load i18n %} + {% trans %} to all admin/user templates.
Run from soloapi-dj/:
    python apply_i18n_templates.py
"""
import os, re

TDIR = os.path.join(os.path.dirname(__file__), "templates")

# ── helpers ──────────────────────────────────────────────────────────────────

def load_i18n(content: str) -> str:
    """Insert {% load i18n %} right after the first {% extends ... %} tag."""
    if "{% load i18n %}" in content:
        return content
    # If there's an extends tag, put load i18n after it
    match = re.search(r"\{%\s*extends\s+['\"][^'\"]+['\"]\s*%\}", content)
    if match:
        pos = match.end()
        return content[:pos] + "\n{% load i18n %}" + content[pos:]
    # No extends: prepend at top
    return "{% load i18n %}\n" + content


def r(content: str, old: str, new: str, count: int = 1) -> str:
    """Replace a string exactly once (or 'count' times)."""
    if old not in content:
        print(f"  WARN: string not found: {old[:60]!r}")
        return content
    return content.replace(old, new, count)


def patch(path: str, *replacements) -> None:
    full = os.path.join(TDIR, path)
    if not os.path.exists(full):
        print(f"SKIP (not found): {path}")
        return
    with open(full, encoding="utf-8") as f:
        content = f.read()
    content = load_i18n(content)
    for old, new in replacements:
        content = r(content, old, new)
    with open(full, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"  OK: {path}")


# ── gateway/dashboard.html ────────────────────────────────────────────────────

patch("gateway/dashboard.html",
    ('{% block page_title %}Dashboard — SoloAPI{% endblock %}',
     '{% block page_title %}{% trans "Dashboard" %} — SoloAPI{% endblock %}'),
    ('<span class="text-surface-600">Dashboard</span>',
     '<span class="text-surface-600">{% trans "Dashboard" %}</span>'),
    ('<h1 class="page-title">Dashboard</h1>',
     '<h1 class="page-title">{% trans "Dashboard" %}</h1>'),
    ('System overview and today\'s activity',
     '{% trans "System overview and today\'s activity" %}'),
    ('>Refresh\n    </button>',
     '>{% trans "Refresh" %}\n    </button>'),
    ('>Total Users<',
     '>{% trans "Total Users" %}<'),
    ('>API keys in use<',
     '>{% trans "API keys in use" %}<'),
    ('>Active Keys<',
     '>{% trans "Active Keys" %}<'),
    ('>Enabled providers<',
     '>{% trans "Enabled providers" %}<'),
    ('>Total Balance<',
     '>{% trans "Total Balance" %}<'),
    ('>Across all users<',
     '>{% trans "Across all users" %}<'),
    ('>Today<',
     '>{% trans "Today" %}<'),
    ('>Requests<',
     '>{% trans "Requests" %}<'),
    ('>Cost<',
     '>{% trans "Cost" %}<'),
    ('>Input Tokens<',
     '>{% trans "Input Tokens" %}<'),
    ('>Output:<',
     '>{% trans "Output:" %}<'),
    ('>All-time Requests<',
     '>{% trans "All-time Requests" %}<'),
    ('>Quick Actions<',
     '>{% trans "Quick Actions" %}<'),
    ('>Manage Users<',
     '>{% trans "Manage Users" %}<'),
    ('>Manage Providers<',
     '>{% trans "Manage Providers" %}<'),
    ('>View Logs<',
     '>{% trans "View Logs" %}<'),
    ('>Model Pricing<',
     '>{% trans "Model Pricing" %}<'),
)

# ── gateway/providers/list.html ───────────────────────────────────────────────

patch("gateway/providers/list.html",
    ('Manage upstream AI provider connections',
     '{% trans "Manage upstream AI provider connections" %}'),
    ('>Failover<',
     '>{% trans "Failover" %}<'),
    ('>Official<',
     '>{% trans "Official" %}<'),
    ('placeholder="Search providers..."',
     'placeholder="{% trans "Search providers..." %}"'),
    ('>All Status<',
     '>{% trans "All Status" %}<'),
    ('>Enabled<',
     '>{% trans "Enabled" %}<', ),  # first occurrence (Total/Enabled/Failover pills)
)

# ── gateway/providers/form.html ───────────────────────────────────────────────

patch("gateway/providers/form.html",
    ('>Edit Provider<',
     '>{% trans "Edit Provider" %}<'),
    ('Creating from template:',
     '{% trans "Creating from template:" %}'),
    ('Fill in the API Key below',
     '{% trans "Fill in the API Key below — all other fields are pre-filled." %}',),
    ('Fill in the API Key below — all other fields are pre-filled.',
     '{% trans "Fill in the API Key below — all other fields are pre-filled." %}',),
    ('>Name *<',
     '>{% trans "Name" %} *<'),
    ('>Provider Type<',
     '>{% trans "Provider Type" %}<'),
    ('>App Type<',
     '>{% trans "App Type" %}<'),
    ('>Category<',
     '>{% trans "Category" %}<'),
    ('>Base URL<',
     '>{% trans "Base URL" %}<'),
    ('(fallback, single-protocol)',
     '{% trans "(fallback, single-protocol)" %}'),
    ('>OpenAI URL<',
     '>{% trans "OpenAI URL" %}<'),
    ('>Anthropic URL<',
     '>{% trans "Anthropic URL" %}<'),
    ('>API Key<',
     '>{% trans "API Key" %}<'),
    ('>API Key Header<',
     '>{% trans "API Key Header" %}<'),
    ('>Default Model<',
     '>{% trans "Default Model" %}<'),
    ('>Weight<',
     '>{% trans "Weight" %}<'),
    ('>Cost Multiplier<',
     '>{% trans "Cost Multiplier" %}<'),
    ('>Daily Limit (USD)<',
     '>{% trans "Daily Limit (USD)" %}<'),
    ('>Monthly Limit (USD)<',
     '>{% trans "Monthly Limit (USD)" %}<'),
    ('>Supported Models (one per line)<',
     '>{% trans "Supported Models (one per line)" %}<'),
    ('>Model Mappings (JSON)<',
     '>{% trans "Model Mappings (JSON)" %}<'),
    ('>Config (JSON)<',
     '>{% trans "Config (JSON)" %}<'),
    ('>Headers (JSON)<',
     '>{% trans "Headers (JSON)" %}<'),
    ('>Failover Pool<',
     '>{% trans "Failover Pool" %}<'),
    ('>Notes<',
     '>{% trans "Notes" %}<'),
    ('>⚡ Test Connection<',
     '>⚡ {% trans "Test Connection" %}<'),
    ('>Testing…<',
     '>{% trans "Testing…" %}<'),
    ('>Provider Keys<',
     '>{% trans "Provider Keys" %}<'),
    ('>Add Key<',
     '>{% trans "Add Key" %}<'),
    ('>Add Provider Key<',
     '>{% trans "Add Provider Key" %}<'),
    ('>Platform Model<',
     '>{% trans "Platform Model" %}<'),
    ('>Provider Model<',
     '>{% trans "Provider Model" %}<'),
    ('>Model Mappings<',
     '>{% trans "Model Mappings" %}<'),
)

# ── gateway/providers/partials/row.html ──────────────────────────────────────

patch("gateway/providers/partials/row.html",
    ('title="Save as template"',
     'title="{% trans "Save as template" %}"'),
    ('>Edit<',
     '>{% trans "Edit" %}<'),
    ('>Delete<',
     '>{% trans "Delete" %}<'),
    ("hx-confirm=\"Delete provider '",
     '{% trans "Delete provider" %} \''),
)

# ── gateway/providers/partials/table.html ─────────────────────────────────────

patch("gateway/providers/partials/table.html",
    ('<th>Provider</th>', '<th>{% trans "Provider" %}</th>'),
    ('<th>Type</th>', '<th>{% trans "Type" %}</th>'),
    ('<th>Default Model</th>', '<th>{% trans "Default Model" %}</th>'),
    ('<th>Models</th>', '<th>{% trans "Models" %}</th>'),
    ('<th>Weight</th>', '<th>{% trans "Weight" %}</th>'),
    ('<th>Enabled</th>', '<th>{% trans "Enabled" %}</th>'),
    ('<th class="text-right">Actions</th>', '<th class="text-right">{% trans "Actions" %}</th>'),
    ('No providers found', '{% trans "No providers found" %}'),
)

# ── gateway/providers/partials/keys_table.html ────────────────────────────────

patch("gateway/providers/partials/keys_table.html",
    ('<th>Name</th>', '<th>{% trans "Name" %}</th>'),
    ('<th>Key</th>', '<th>{% trans "Key" %}</th>'),
    ('<th>Requests</th>', '<th>{% trans "Requests" %}</th>'),
    ('<th>Errors</th>', '<th>{% trans "Errors" %}</th>'),
    ('<th>Active</th>', '<th>{% trans "Active" %}</th>'),
    ('<th class="text-right">Actions</th>', '<th class="text-right">{% trans "Actions" %}</th>'),
    ('>Delete</button>', '>{% trans "Delete" %}</button>'),
    ('hx-confirm="Delete this key?"',
     'hx-confirm="{% trans "Delete this key?" %}"'),
    ('No keys configured', '{% trans "No keys configured" %}'),
)

# ── gateway/providers/partials/templates_tab.html ─────────────────────────────

patch("gateway/providers/partials/templates_tab.html",
    ('>Custom<', '>{% trans "Custom" %}<'),
    ('>Del<', '>{% trans "Del" %}<'),
    ('No templates yet.', '{% trans "No templates yet." %}'),
    ('>Create one<', '>{% trans "Create one" %}<'),
    ('or add a provider and save it as a template.',
     '{% trans "or add a provider and save it as a template." %}'),
    ('>more<', '>{% trans "more" %}<'),
    ('>Edit<', '>{% trans "Edit" %}<'),
)

# ── gateway/providers/template_form.html ─────────────────────────────────────

patch("gateway/providers/template_form.html",
    ('>Edit Template<', '>{% trans "Edit Template" %}<'),
    ('>New Provider Template<', '>{% trans "New Provider Template" %}<'),
    ('← Back to templates', '{% trans "← Back to templates" %}'),
    ('>Name *<', '>{% trans "Name" %} *<'),
    ('>Slug<', '>{% trans "Slug" %}<'),
    ('(unique identifier)', '{% trans "(unique identifier)" %}'),
    ('>Description<', '>{% trans "Description" %}<'),
    ('>Provider Type<', '>{% trans "Provider Type" %}<'),
    ('>App Type<', '>{% trans "App Type" %}<'),
    ('>Category<', '>{% trans "Category" %}<'),
    ('>API Key Header<', '>{% trans "API Key Header" %}<'),
    ('>Base URL<', '>{% trans "Base URL" %}<'),
    ('(fallback / Gemini)', '{% trans "(fallback / Gemini)" %}'),
    ('>OpenAI URL<', '>{% trans "OpenAI URL" %}<'),
    ('>Anthropic URL<', '>{% trans "Anthropic URL" %}<'),
    ('>Default Model<', '>{% trans "Default Model" %}<'),
    ('>Sort Index<', '>{% trans "Sort Index" %}<'),
    ('>Website URL<', '>{% trans "Website URL" %}<'),
    ('>Supported Models<', '>{% trans "Supported Models" %}<'),
    ('(one per line)', '{% trans "(one per line)" %}'),
)

# ── gateway/users/list.html ───────────────────────────────────────────────────

patch("gateway/users/list.html",
    ('Manage user accounts and balances',
     '{% trans "Manage user accounts and balances" %}'),
    ('>New User<', '>{% trans "New User" %}<'),
    ('>Active<', '>{% trans "Active" %}<'),
    ('>Admins<', '>{% trans "Admins" %}<'),
    ('placeholder="Search by username or email…"',
     'placeholder="{% trans "Search by username or email…" %}"'),
)

# ── gateway/users/form.html ───────────────────────────────────────────────────

patch("gateway/users/form.html",
    ('>Edit User<', '>{% trans "Edit User" %}<'),
    ('>New User<', '>{% trans "New User" %}<'),
    ('>Username<', '>{% trans "Username" %}<'),
    ('>Display Name<', '>{% trans "Display Name" %}<'),
    ('>Email<', '>{% trans "Email" %}<'),
    ('>Password<', '>{% trans "Password" %}<'),
    ('(leave blank to keep)', '{% trans "(leave blank to keep)" %}'),
    ('>Role<', '>{% trans "Role" %}<'),
    ('>Status<', '>{% trans "Status" %}<'),
    ('>Notes<', '>{% trans "Notes" %}<'),
)

# ── gateway/users/partials/table.html ────────────────────────────────────────

patch("gateway/users/partials/table.html",
    ('<th>Username</th>', '<th>{% trans "Username" %}</th>'),
    ('<th>Display Name</th>', '<th>{% trans "Display Name" %}</th>'),
    ('<th>Email</th>', '<th>{% trans "Email" %}</th>'),
    ('<th>Role</th>', '<th>{% trans "Role" %}</th>'),
    ('<th>Status</th>', '<th>{% trans "Status" %}</th>'),
    ('<th>Balance</th>', '<th>{% trans "Balance" %}</th>'),
    ('<th>Created</th>', '<th>{% trans "Created" %}</th>'),
    ('<th class="text-right">Actions</th>', '<th class="text-right">{% trans "Actions" %}</th>'),
    ('No users found', '{% trans "No users found" %}'),
)

# ── gateway/users/partials/row.html ──────────────────────────────────────────

patch("gateway/users/partials/row.html",
    ('>Transactions<', '>{% trans "Transactions" %}<'),
    ('>Adjust Balance<', '>{% trans "Adjust Balance" %}<'),
    ('>Edit<', '>{% trans "Edit" %}<'),
    ('>Reset Password<', '>{% trans "Reset Password" %}<'),
    ('>Delete<', '>{% trans "Delete" %}<'),
)

# ── gateway/users/balance.html ────────────────────────────────────────────────

patch("gateway/users/balance.html",
    ('>Adjust Balance: {{ user_obj.username }}<',
     '>{% trans "Adjust Balance" %}: {{ user_obj.username }}<'),
    ('>Current Balance<', '>{% trans "Current Balance" %}<'),
    ('Amount (positive=add, negative=deduct)',
     '{% trans "Amount (positive=add, negative=deduct)" %}'),
    ('>Description<', '>{% trans "Description" %}<'),
    ('>Apply<', '>{% trans "Apply" %}<'),
)

# ── gateway/keys/list.html ────────────────────────────────────────────────────

patch("gateway/keys/list.html",
    ('>Virtual API Keys<', '>{% trans "Virtual API Keys" %}<'),
    ('>New Key<', '>{% trans "New Key" %}<'),
    ('placeholder="Search keys..."',
     'placeholder="{% trans "Search keys..." %}"'),
)

# ── gateway/keys/partials/table.html ─────────────────────────────────────────

patch("gateway/keys/partials/table.html",
    ('<th>Name</th>', '<th>{% trans "Name" %}</th>'),
    ('<th>Key</th>', '<th>{% trans "Key" %}</th>'),
    ('<th>User</th>', '<th>{% trans "User" %}</th>'),
    ('<th>Status</th>', '<th>{% trans "Status" %}</th>'),
    ('<th>Requests</th>', '<th>{% trans "Requests" %}</th>'),
    ('<th>Cost</th>', '<th>{% trans "Cost" %}</th>'),
    ('<th class="text-right">Actions</th>', '<th class="text-right">{% trans "Actions" %}</th>'),
    ('No API keys found', '{% trans "No API keys found" %}'),
)

# ── user/keys.html ────────────────────────────────────────────────────────────

patch("user/keys.html",
    ('>My API Keys<', '>{% trans "My API Keys" %}<'),
    ('>Create New Key<', '>{% trans "Create New Key" %}<'),
    ('>Name<', '>{% trans "Name" %}<'),
    ('>Daily Limit (USD)<', '>{% trans "Daily Limit (USD)" %}<'),
    ('>Create Key<', '>{% trans "Create Key" %}<'),
    ('<th>Key</th>', '<th>{% trans "Key" %}</th>'),
    ('<th>Status</th>', '<th>{% trans "Status" %}</th>'),
    ('<th>Requests</th>', '<th>{% trans "Requests" %}</th>'),
    ('<th>Created</th>', '<th>{% trans "Created" %}</th>'),
    ('<th class="text-right">Actions</th>', '<th class="text-right">{% trans "Actions" %}</th>'),
    ('>Active<', '>{% trans "Active" %}<'),
    ('>Inactive<', '>{% trans "Inactive" %}<'),
    ('hx-confirm="Delete this key?"',
     'hx-confirm="{% trans "Delete this key?" %}"'),
    ('No API keys yet. Create one above.',
     '{% trans "No API keys yet. Create one above." %}'),
    ('<th>Name</th>', '<th>{% trans "Name" %}</th>'),
)

# ── user/account.html ────────────────────────────────────────────────────────

patch("user/account.html",
    ('>My Account<', '>{% trans "My Account" %}<'),
    ('>Profile<', '>{% trans "Profile" %}<'),
    ('>Username:<', '>{% trans "Username:" %}<'),
    ('>Display Name:<', '>{% trans "Display Name:" %}<'),
    ('>Role:<', '>{% trans "Role:" %}<'),
    ('>Status:<', '>{% trans "Status:" %}<'),
    ('>Email:<', '>{% trans "Email:" %}<'),
    ('>Balance:<', '>{% trans "Balance:" %}<'),
    ('>Last Login:<', '>{% trans "Last Login:" %}<'),
    ('>Joined:<', '>{% trans "Joined:" %}<'),
    ('>Change Password<', '>{% trans "Change Password" %}<'),
    ('>Current Password<', '>{% trans "Current Password" %}<'),
    ('>New Password<', '>{% trans "New Password" %}<'),
    ('>Confirm New Password<', '>{% trans "Confirm New Password" %}<'),
)

# ── user/models.html ─────────────────────────────────────────────────────────

patch("user/models.html",
    ('>Available Models<', '>{% trans "Available Models" %}<'),
    ('placeholder="Search models..."',
     'placeholder="{% trans "Search models..." %}"'),
)

# ── user/partials/models_table.html ──────────────────────────────────────────

patch("user/partials/models_table.html",
    ('<th>Model</th>', '<th>{% trans "Model" %}</th>'),
    ('<th>Input $/M</th>', '<th>{% trans "Input $/M" %}</th>'),
    ('<th>Output $/M</th>', '<th>{% trans "Output $/M" %}</th>'),
    ('<th>Context</th>', '<th>{% trans "Context" %}</th>'),
    ('<th>Capabilities</th>', '<th>{% trans "Capabilities" %}</th>'),
    ('<th>Status</th>', '<th>{% trans "Status" %}</th>'),
    ('>Vision<', '>{% trans "Vision" %}<'),
    ('>Stream<', '>{% trans "Stream" %}<'),
    ('>Func<', '>{% trans "Func" %}<'),
    ('>Active<', '>{% trans "Active" %}<'),
    ('No models available', '{% trans "No models available" %}'),
)

# ── user/logs.html ────────────────────────────────────────────────────────────

patch("user/logs.html",
    ('>Consumption<', '>{% trans "Consumption" %}<'),
    ('>Today Cost<', '>{% trans "Today Cost" %}<'),
    ('>Total Cost<', '>{% trans "Total Cost" %}<'),
    ('>Balance<', '>{% trans "Balance" %}<'),
    ('>Active Keys<', '>{% trans "Active Keys" %}<'),
    ('placeholder="Search by model..."',
     'placeholder="{% trans "Search by model..." %}"'),
)

# ── user/partials/logs_table.html ─────────────────────────────────────────────

patch("user/partials/logs_table.html",
    ('<th>Time</th>', '<th>{% trans "Time" %}</th>'),
    ('<th>Provider</th>', '<th>{% trans "Provider" %}</th>'),
    ('<th>Model</th>', '<th>{% trans "Model" %}</th>'),
    ('<th>In</th>', '<th>{% trans "In" %}</th>'),
    ('<th>Out</th>', '<th>{% trans "Out" %}</th>'),
    ('<th>Cost</th>', '<th>{% trans "Cost" %}</th>'),
    ('<th>Latency</th>', '<th>{% trans "Latency" %}</th>'),
    ('<th>Status</th>', '<th>{% trans "Status" %}</th>'),
    ('>Previous<', '>{% trans "Previous" %}<'),
    ('>Next<', '>{% trans "Next" %}<'),
    ('Page {{ page }}', '{% trans "Page" %} {{ page }}'),
    ('No request logs', '{% trans "No request logs" %}'),
)

# ── user/key_created.html ────────────────────────────────────────────────────

patch("user/key_created.html",
    ('>API Key Created!<', '>{% trans "API Key Created!" %}<'),
    ('Copy your key now - you won\'t see it again!',
     '{% trans "Copy your key now - you won\'t see it again!" %}'),
    ("x-text=\"copied ? 'Copied!' : 'Copy'\"",
     "x-text=\"copied ? '{% trans \"Copied!\" %}' : '{% trans \"Copy\" %}'\""),
    ('>Back to My Keys<', '>{% trans "Back to My Keys" %}<'),
)

print("\nDone.")

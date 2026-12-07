{
    'name': 'ALTER3D 2-Brain Darja AI Co-Pilot, Public Closer & Vocaux Engine',
    'version': '19.0.1.0.0',
    'category': 'Productivity/AI',
    'summary': '2-Brain Zero-Trust Darja AI (Isolated Public Closer + Role-Scoped In-ERP Co-Pilot), OpenCode/DeepSeek Gateway, Vocaux & PRO-12 COD Rescue',
    'description': """
ALTER3D ERP Phase 16 2-Brain Zero-Trust Darja AI Co-Pilot Module (Odoo 19.0 Community, LGPL-3).
Implements:
- P16-01 & AI-01: Pluggable AI provider gateway (simulation_local $0 default, deepseek_v4_flash, opencode_api) with max_daily_tokens caps, append-only usage audit, RC-4 secret field protection, and Zero-Trust server-side payload scrubber
- Brain #1 (alter3d.ai.public.closer): Isolated catalog-only public closer mirroring darja_arabic, arabizi, french, and english in 1-3 concise human-like bubbles (4-12s typing delay), silent PRO-07 owner handoffs (anger, price-floor haggling, complex CAD), pluggable .ogg/opus Vocaux voice engine, and PRO-12 30-min unconfirmed COD rescue strictly gated by R-21 consent & STOP opt-out
- Brain #2 (alter3d.ai.thread, alter3d.ai.proposal, alter3d.ai.briefing): Role-scoped in-ERP co-pilot executing read tools strictly under self.env.user (never .sudo()), draft-only mutating proposals requiring explicit human approval (AI cannot self-approve or mutate posted moves), prompt-injection defense with RC-4 sanitized audit logging, and Morning/Evening Owner Briefings + Missed-Task Watchdog
""",
    'author': 'ALTER3D',
    'license': 'LGPL-3',
    'depends': [
        'alter3d_analytics',
        'alter3d_whatsapp',
    ],
    'data': [
        'security/ai_copilot_security.xml',
        'security/ir.model.access.csv',
        'data/ai_sequences.xml',
        'views/ai_copilot_views.xml',
    ],
    'installable': True,
    'application': True,
}

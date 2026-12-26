"""Theme colour tokens, shared by the graphical interfaces. No UI imports here.

``border`` is the frame style: heavy frames for the two ring themes.
"""

TOKENS: dict[str, dict] = {
    "mordor": {
        "label": "Mordor", "dark": True, "border": "heavy",
        "background": "#0d0a09", "surface": "#171210", "foreground": "#d8ccc0",
        "primary": "#ff6a1f", "accent": "#e0b040", "error": "#f0524a", "success": "#8fae5a",
    },
    "fellowship": {
        "label": "Lord of the Rings (bold forest and gold)", "dark": True, "border": "double",
        "background": "#10170f", "surface": "#1a2418", "foreground": "#eadfbd",
        "primary": "#d4af37", "accent": "#9fc0a0", "error": "#e8685a", "success": "#8cbf6a",
    },
    "plain-light": {
        "label": "Light", "dark": False, "border": "round",
        "background": "#fafafa", "surface": "#ffffff", "foreground": "#1f2328",
        "primary": "#0b5cad", "accent": "#8a5a00", "error": "#b3261e", "success": "#1a6b32",
    },
    "plain-dark": {
        "label": "Dark", "dark": True, "border": "round",
        "background": "#121417", "surface": "#1b1f24", "foreground": "#e6e8eb",
        "primary": "#6cb0ff", "accent": "#e3b341", "error": "#ff7b72", "success": "#6fcf7f",
    },
}
DEFAULT_THEME = "mordor"

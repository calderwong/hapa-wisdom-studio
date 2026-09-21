from __future__ import annotations

import re
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class AccessibilityHTMLParser(HTMLParser):
    VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[tuple[str, dict[str, str | None]]] = []
        self.elements: list[tuple[str, dict[str, str | None], bool]] = []
        self.ids: list[str] = []
        self.by_id: dict[str, tuple[str, dict[str, str | None]]] = {}
        self.labels_for: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        inside_label = any(ancestor == "label" for ancestor, _ in self.stack)
        self.elements.append((tag, attributes, inside_label))
        identifier = attributes.get("id")
        if identifier:
            self.ids.append(identifier)
            self.by_id[identifier] = (tag, attributes)
        if tag == "label" and attributes.get("for"):
            self.labels_for.add(str(attributes["for"]))
        if tag not in self.VOID_TAGS:
            self.stack.append((tag, attributes))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if self.stack and self.stack[-1][0] == tag:
            self.stack.pop()

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                return


def relative_luminance(hex_color: str) -> float:
    channels = [int(hex_color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
    return (0.2126 * linear[0]) + (0.7152 * linear[1]) + (0.0722 * linear[2])


def contrast_ratio(foreground: str, background: str) -> float:
    lighter, darker = sorted((relative_luminance(foreground), relative_luminance(background)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


class WebAccessibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        cls.mode_javascript = (ROOT / "web" / "mode-studio.js").read_text(encoding="utf-8")
        cls.styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        cls.parser = AccessibilityHTMLParser()
        cls.parser.feed(cls.html)

    def test_page_has_unique_ids_skip_link_and_named_landmarks(self) -> None:
        duplicates = sorted(identifier for identifier in set(self.parser.ids) if self.parser.ids.count(identifier) > 1)
        self.assertEqual([], duplicates)
        self.assertIn('<a class="skip-link" href="#main-content">', self.html)
        main_tag, main_attrs = self.parser.by_id["main-content"]
        self.assertEqual("main", main_tag)
        self.assertEqual("-1", main_attrs.get("tabindex"))
        self.assertRegex(self.html, r'<nav class="rail" aria-label="Primary Studio workspaces">')
        self.assertRegex(self.html, r'<header class="topbar">')

    def test_views_and_navigation_publish_their_relationship_and_hidden_state(self) -> None:
        nav_buttons = [attrs for tag, attrs, _ in self.parser.elements if tag == "button" and "nav-item" in str(attrs.get("class", "")).split()]
        views = [(attrs.get("id"), attrs) for tag, attrs, _ in self.parser.elements if tag == "section" and "view" in str(attrs.get("class", "")).split()]
        self.assertEqual(12, len(nav_buttons))
        self.assertEqual(12, len(views))
        workspace_buttons = [attrs for tag, attrs, _ in self.parser.elements if tag == "button" and "workspace-nav-item" in str(attrs.get("class", "")).split()]
        self.assertEqual(["write", "story", "cards", "review", "learn"], [attrs.get("data-workspace") for attrs in workspace_buttons])
        controlled = {attrs.get("aria-controls") for attrs in nav_buttons}
        self.assertEqual({identifier for identifier, _ in views}, controlled)
        for attrs in nav_buttons:
            self.assertEqual("button", attrs.get("type"))
        for identifier, attrs in views:
            labelled_by = attrs.get("aria-labelledby")
            self.assertIn(labelled_by, self.parser.by_id, identifier)
            self.assertEqual(identifier != "view-studio", "hidden" in attrs)
        self.assertIn("node.hidden = !selected", self.javascript)
        self.assertIn("button.setAttribute('aria-current', 'page')", self.javascript)

    def test_every_static_form_control_has_an_accessible_name(self) -> None:
        missing: list[str] = []
        for tag, attrs, inside_label in self.parser.elements:
            if tag not in {"input", "select", "textarea"} or attrs.get("type") == "hidden":
                continue
            identifier = str(attrs.get("id") or attrs.get("name") or tag)
            named = bool(
                inside_label
                or attrs.get("aria-label")
                or attrs.get("aria-labelledby")
                or attrs.get("id") in self.parser.labels_for
            )
            if not named:
                missing.append(identifier)
        self.assertEqual([], missing)

    def test_all_static_and_generated_buttons_have_an_explicit_type(self) -> None:
        missing_static = [attrs.get("id") or attrs.get("class") or "button" for tag, attrs, _ in self.parser.elements if tag == "button" and not attrs.get("type")]
        missing_generated = []
        generated_javascript = self.javascript + "\n" + self.mode_javascript
        for match in re.finditer(r"<button\b(?P<attrs>[^>]*)>", generated_javascript):
            if not re.search(r"\btype\s*=", match.group("attrs")):
                missing_generated.append(generated_javascript.count("\n", 0, match.start()) + 1)
        self.assertEqual([], missing_static)
        self.assertEqual([], missing_generated)

    def test_custom_interactions_support_keyboard_selection_and_focus_handoff(self) -> None:
        for fragment in (
            "['ArrowDown','ArrowRight']",
            "['ArrowUp','ArrowLeft']",
            "['Home','End']",
            "event.key === 'Enter' || event.key === ' '",
            'role="button" tabindex="0" ${selected ? \'aria-current="true"\' : \'\'}',
            'type="button" data-project=',
            "focusSoon($('#card-dossier'))",
            "focusSoon($('#storyboard-detail'))",
            "if (restoreFocus) focusSoon($$('[data-causality-target]'",
        ):
            self.assertIn(fragment, self.javascript)
        for identifier in ("card-dossier", "storyboard-detail", "causality-detail", "tag-registry-result"):
            _, attrs = self.parser.by_id[identifier]
            self.assertEqual("-1", attrs.get("tabindex"), identifier)

    def test_statuses_and_errors_are_exposed_without_stealing_focus(self) -> None:
        _, assertive = self.parser.by_id["assertive-announcer"]
        self.assertEqual("alert", assertive.get("role"))
        self.assertEqual("assertive", assertive.get("aria-live"))
        for identifier in (
            "health-label",
            "ai-readiness",
            "manuscript-meta",
            "storyboard-generation-status",
            "semantic-distillation-status",
            "card-answer-status",
            "avatar-registry-note",
        ):
            self.assertIn(identifier, self.parser.by_id)
        self.assertIn("announceError(error.message)", self.javascript)
        self.assertIn("window.requestAnimationFrame(() => { node.textContent", self.javascript)
        self.assertRegex(self.html, r'id="toast"[^>]*role="status"[^>]*aria-live="polite"')

    def test_focus_visibility_reduced_motion_and_mobile_navigation_contracts(self) -> None:
        for selector in (".skip-link", "a:focus-visible", "summary:focus-visible", "[hidden]", ".visually-hidden"):
            self.assertIn(selector, self.styles)
        self.assertIn("@media (prefers-reduced-motion: reduce)", self.styles)
        self.assertIn("animation:none!important", self.styles)
        self.assertIn("transform:none!important", self.styles)
        self.assertIn("prefersReducedMotion() ? 'auto' : 'smooth'", self.javascript)
        mobile = re.search(r"@media \(max-width: 720px\) \{ (?P<body>.*?) \}\n@media", self.styles, re.DOTALL)
        self.assertIsNotNone(mobile)
        mobile_body = mobile.group("body")
        self.assertIn(".rail{position:sticky", mobile_body)
        self.assertIn(".nav-item{flex:0 0 auto;width:auto;min-height:44px", mobile_body)
        self.assertIn("font-size:10px", mobile_body)
        self.assertNotIn(".rail{position:fixed", mobile_body)
        self.assertIn(".avatar-roster{grid-template-columns:1fr}", mobile_body)

    def test_repaired_secondary_text_colors_meet_normal_text_contrast(self) -> None:
        for foreground in ("#91a0be", "#9aa7c0", "#95a2bb", "#9aa7bd"):
            self.assertGreaterEqual(contrast_ratio(foreground, "#070910"), 4.5, foreground)
            self.assertIn(foreground, self.styles)
        for replaced_color in ("#536078", "#657088", "#5e6980"):
            self.assertNotIn(replaced_color, self.styles)

    def test_javascript_is_syntax_clean_and_contains_no_debug_console_or_inline_handlers(self) -> None:
        completed = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "app.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)
        mode_completed = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "mode-studio.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, mode_completed.returncode, mode_completed.stderr)
        self.assertNotRegex(self.javascript, r"\bconsole\.(?:log|warn|error|debug)\b")
        self.assertNotRegex(self.mode_javascript, r"\bconsole\.(?:log|warn|error|debug)\b")
        self.assertNotRegex(self.html, r"\son(?:click|keydown|keyup|submit|change|input)\s*=")


if __name__ == "__main__":
    unittest.main()

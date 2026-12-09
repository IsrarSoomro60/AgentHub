/** @type {import('tailwindcss').Config} */
// Every colour here points at a CSS variable in src/styles/tokens.css. Change a token there and the whole app follows.
const token = (name) => `rgb(var(--color-${name}) / <alpha-value>)`;

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        background: token("background"),
        surface: { DEFAULT: token("surface"), muted: token("surface-muted") },
        border: { DEFAULT: token("border"), strong: token("border-strong") },
        ink: { DEFAULT: token("ink"), secondary: token("ink-secondary"), muted: token("ink-muted"), inverse: token("ink-inverse") },
        primary: {
          DEFAULT: token("primary"), hover: token("primary-hover"), text: token("primary-text"),
          soft: token("primary-soft"), muted: token("primary-muted"), foreground: token("ink-inverse"),
        },
        success: { DEFAULT: token("success"), soft: token("success-soft"), text: token("success-text") },
        warning: { DEFAULT: token("warning"), soft: token("warning-soft"), text: token("warning-text") },
        danger: { DEFAULT: token("danger"), hover: token("danger-hover"), soft: token("danger-soft"), text: token("danger-text") },
        info: { DEFAULT: token("info"), soft: token("info-soft"), text: token("info-text") },
        neutral: { soft: token("neutral-soft"), text: token("neutral-text") },
        code: { DEFAULT: token("code"), text: token("code-text") },
        // Legacy alias kept so screens that are not redesigned yet pick up the new palette automatically.
        brand: { 50: token("primary-soft"), 100: token("primary-muted"), 500: token("primary"), 600: token("primary"), 700: token("primary-hover") },
      },
      fontFamily: {
        sans: ["'Inter Variable'", "Inter", "ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      borderRadius: { control: "var(--radius-control)", card: "var(--radius-card)" },
      boxShadow: { card: "var(--shadow-card)", popover: "var(--shadow-popover)", modal: "var(--shadow-modal)" },
      spacing: { sidebar: "var(--sidebar-width)", topbar: "var(--topbar-height)" },
      keyframes: {
        "fade-in": { from: { opacity: "0" }, to: { opacity: "1" } },
        "scale-in": { from: { opacity: "0", transform: "translateY(4px) scale(0.98)" }, to: { opacity: "1", transform: "translateY(0) scale(1)" } },
        "slide-in-right": { from: { opacity: "0", transform: "translateX(16px)" }, to: { opacity: "1", transform: "translateX(0)" } },
        shimmer: { "100%": { transform: "translateX(100%)" } },
      },
      animation: {
        "fade-in": "fade-in 150ms ease-out",
        "scale-in": "scale-in 180ms cubic-bezier(0.16, 1, 0.3, 1)",
        "slide-in-right": "slide-in-right 220ms cubic-bezier(0.16, 1, 0.3, 1)",
        shimmer: "shimmer 1.4s infinite",
      },
    },
  },
  plugins: [],
};

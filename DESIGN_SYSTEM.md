# QueryWise — Visual Design System

**Theme name:** Quiet Intelligence  
**Direction:** Premium, calm, data-forward SaaS.  
**Core feeling:** Clear, capable, trustworthy, human and precise.

## 1. Design principles

1. **Clarity before decoration:** strong hierarchy, generous whitespace and short labels.
2. **Calm confidence:** warm neutrals, deep ink and restrained teal. Avoid neon gradients and excessive glass effects.
3. **Data is the hero:** charts and tables should be readable before they are ornamental.
4. **Human AI:** use conversational language; avoid technical error messages in the main path.
5. **Trust is visible:** display source, metric definition, freshness and validation state near the answer.
6. **Progressive disclosure:** put technical details (SQL, query plan, schema) behind an expandable panel.
7. **Accessible by default:** contrast, keyboard support, focus states, text labels and reduced-motion behavior.

## 2. Brand identity

- Product name: **QueryWise**
- Descriptor: **Your business data, understood.**
- Brand mark direction: compact geometric four-point/linked-node mark, suggesting sources becoming one understandable answer.
- Voice: direct, helpful, transparent and calm.
- Avoid: “100% accurate”, “perfect answer”, “AI knows everything”, or claims that imply the model can access data outside the approved connection scope.

## 3. Color tokens

### Core palette

| Token | Hex | Use |
|---|---|---|
| `--qw-ink-950` | `#17231F` | Primary text, dark sidebar |
| `--qw-ink-700` | `#43534D` | Secondary text |
| `--qw-moss-700` | `#176B5B` | Primary action / brand |
| `--qw-moss-600` | `#21806D` | Hover / active brand |
| `--qw-mint-100` | `#E4F2EC` | Soft success / active surfaces |
| `--qw-canvas` | `#F5F7F4` | App background |
| `--qw-surface` | `#FFFFFF` | Cards and dialogs |
| `--qw-line` | `#E3E9E4` | Borders and separators |
| `--qw-muted` | `#75837D` | Muted text and icons |
| `--qw-amber-700` | `#9B641C` | Warning text |
| `--qw-amber-100` | `#FFF3DC` | Warning surface |
| `--qw-red-700` | `#A23F3F` | Error text |
| `--qw-red-100` | `#FBEAEA` | Error surface |
| `--qw-blue-700` | `#365F9D` | Informational state |
| `--qw-blue-100` | `#EAF1FB` | Information surface |

### Color usage rules

- Teal is the primary action color; do not use it for every decorative element.
- Success, warning, error and info states always include text/icon, not color alone.
- Use dark ink for text. Do not place small body text in pale accent colors.
- Avoid pure black and pure gray as the dominant interface palette.
- In dark surfaces, keep body text contrast high and avoid large blocks of low-contrast gray.

## 4. Typography

Use **Inter** where available, with system fallbacks: `Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`.

| Style | Size | Weight | Line height | Use |
|---|---:|---:|---:|---|
| Display | 32–40 px | 650–700 | 1.12 | Dashboard hero / primary page title |
| H1 | 28–32 px | 650 | 1.2 | Page title |
| H2 | 20–24 px | 620 | 1.25 | Section title |
| H3 | 16–18 px | 620 | 1.3 | Card title |
| Body | 14–16 px | 400–500 | 1.55 | Main interface copy |
| Small | 12–13 px | 400–500 | 1.45 | Metadata and helper copy |
| Label | 11–12 px | 650 | 1.3 | Uppercase field/section labels |
| Code | 12–13 px | 450 | 1.6 | SQL and technical details |

Use tabular numerals for metrics, dates and monetary values. Reserve all-caps for small metadata labels only.

## 5. Layout and spacing

- Desktop app shell: 248 px navigation sidebar + flexible content area.
- Main content maximum width: 1440 px; reading width for chat: 900–1040 px.
- Page gutter: 32 px desktop, 24 px tablet, 16 px mobile.
- Spacing scale: 4, 8, 12, 16, 20, 24, 32, 40, 48, 64 px.
- Card radius: 16 px; compact controls: 10–12 px; pills: 999 px.
- Border: 1 px solid `--qw-line`.
- Shadows: subtle and rare; use elevation only for popovers, command menus and modals.
- Keep card density moderate. Avoid excessive dashboard KPI cards that compete with the primary question composer.

## 6. Application navigation

Primary sidebar:

1. Overview
2. Ask QueryWise
3. Data sources
4. Reports
5. Query history

Workspace / administration area:

- Semantic catalog (admins)
- Team & access (admins)
- Usage & quality (admins)
- Settings

Sidebar behavior:

- Dark ink background; active item uses a muted mint/teal surface.
- Include an icon and readable label for each item.
- Keep current workspace visible near the top.
- On small screens, collapse to a drawer with an accessible menu trigger.

## 7. Key screens and layout requirements

### 7.1 Overview

- Greeting and one-sentence value proposition.
- Prominent “Ask your data” input.
- Connection health summary with count of connected sources.
- Starter prompts tailored to available approved metrics.
- Recent questions and saved reports.
- Avoid empty, generic KPI cards when no data source is connected.

### 7.2 Data sources

- Header: “Your data sources” and clear Add source action.
- Source cards show provider, connection mode, status, selected object count, last tested and freshness.
- Categories: Database, Warehouse, Business app, File, Private connection.
- Wizard steps: choose source → authorize/configure → test → choose scope → discover schema → approve → finish.
- Never show stored secret values after save. Allow rotate/reconnect instead.
- Clearly distinguish Live, Synced and Uploaded badges.

### 7.3 Ask / conversation workspace

- Centered conversation column with readable maximum width.
- Question composer fixed near bottom of conversation, not obscuring results.
- Example prompt chips before first question.
- Assistant responses use concise paragraphs and structured blocks.
- Show progress stages: Understanding → Checking data → Clarification (when required) → Validating → Querying → Preparing answer.
- Preserve context visually: active filters/period can appear as small chips near the conversation.

### 7.4 Clarification card

- Explain why clarification is required in one sentence.
- One primary question at a time.
- 2–5 options with short descriptions and radio/select interaction.
- Include “Other” where appropriate.
- Show selected answer and let the user edit before continuing.
- Do not show raw SQL or internal confidence scores in the decision prompt.

### 7.5 Results

- Plain-language summary first.
- Metric, period, filters and source context directly below the summary.
- Use chart only if the result structure makes a chart useful; never force a pie chart for arbitrary data.
- Data table with sorting/pagination and clear row counts.
- “How this was calculated” panel: metric definition, source objects, joins, filters and freshness.
- SQL panel is optional and clearly labeled as the executed query.
- Actions: export, save report, copy link (permission aware), ask follow-up and give feedback.

### 7.6 Semantic catalog

- Admin-facing table of metrics, dimensions, glossary terms and relationships.
- Columns: business name, technical expression, owner, approval status, last updated, version.
- Separate “Observed metadata” from “Approved business definition”.
- Inferred relationships have a visible review state.

### 7.7 Query history and reports

- Search/filter by question, creator, source, date and status.
- Display outcome and freshness, not only prompt text.
- Re-running a query must re-check current permissions, schema version and data freshness.

## 8. Component specifications

### Buttons

- Primary: filled moss, white text; one primary action per screen section.
- Secondary: white surface, ink text, subtle border.
- Tertiary: quiet text/icon action.
- Destructive: red styling and confirmation for irreversible actions.
- Height: 40–44 px minimum for common actions; 48 px on touch-heavy actions.
- Every button has hover, focus-visible, pressed, disabled and loading states.

### Inputs

- Height 44 px minimum.
- Label always visible; placeholder is not a substitute for a label.
- Helper text below; errors explain how to fix the issue.
- Password/secret fields use reveal control only when needed; saved secret is never returned to client.

### Status badges

- Connected: mint surface + “Connected”.
- Syncing: blue surface + “Syncing”.
- Attention: amber surface + “Needs attention”.
- Disconnected: neutral gray + “Disconnected”.
- Error: red surface + “Failed”.
- Include icon/text; do not rely only on color.

### Tables

- Sticky header for long tables where useful.
- Right-align numeric values and use tabular numerals.
- Truncation should have an accessible full-value view.
- Pagination/row cap must be explicit.
- Empty state should tell the user how to add data or change filters.

### Charts

- Use restrained colors from the palette plus accessible categorical variants.
- Include axis labels, units, legends and data context.
- Do not encode meaning by color alone.
- Provide a table alternative or accessible summary.
- Avoid 3D charts and unnecessary decoration.

### Clarification and error alerts

- Inline contextual alert for non-blocking issues.
- Modal only for irreversible or high-impact confirmation.
- Error copy: what happened, likely cause if known, action to recover, reference ID for support.

## 9. Interaction and motion

- Use 120–180 ms for small state transitions; 180–240 ms for panels/drawers.
- Prefer subtle opacity/translate transitions; avoid spring-heavy motion in business workflows.
- Respect `prefers-reduced-motion`.
- Loading skeletons should resemble the expected content shape.
- Avoid endless spinner states; show stage and provide cancel when applicable.

## 10. Responsive behavior

- Desktop: persistent sidebar and full results layout.
- Tablet: collapsible sidebar, stacked charts and details.
- Mobile: drawer navigation, single-column conversation, horizontally scrollable data table and sticky composer with safe-area padding.
- Do not force wide admin tables into unreadable narrow columns; allow scroll or switch to stacked cards.

## 11. Accessibility requirements

- Target WCAG 2.2 AA.
- All controls keyboard reachable and have visible focus indicators.
- Use semantic headings, form labels and accessible names.
- Dialogs manage focus and return focus on close.
- Charts have a text summary/table alternative.
- Color contrast is checked for text, controls and status labels.
- Live query progress uses appropriate status announcements without overwhelming screen readers.
- Use reduced motion and ensure status updates do not depend on animation.

## 12. Copy and microcopy rules

Prefer:
- “I found two ways to interpret ‘active customer’. Which definition should I use?”
- “This source was last synchronized 18 minutes ago.”
- “I can calculate sales, but profit requires cost data that is not connected.”
- “The query returned 500 rows. This view is showing the first 100.”

Avoid:
- “Ambiguity detected in semantic representation.”
- “AI confidence: 99%” as a correctness claim.
- “Verified” when only execution succeeded.
- “Real-time” for scheduled sync.

## 13. Prototype

Open `querywise-dashboard.html` for a standalone visual concept with a working sample prompt and clarification interaction. It is a design prototype only and does not connect to a real backend.

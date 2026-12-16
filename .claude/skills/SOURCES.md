# Skill sources (copied Dec 16 2026; scanned for network calls, hooks, shell exec and prompt injection)

| Skill folder(s) | Source repo @ commit | License | Notes |
|---|---|---|---|
| ponytail, ponytail-review, ponytail-audit, ponytail-debt | DietrichGebert/ponytail @ c018488 | MIT | Markdown only; the plugin's Node hooks/statusline were left out. |
| ui-ux-pro-max | nextlevelbuilder/ui-ux-pro-max-skill @ 9488abe | MIT | Offline Python search over bundled CSVs; tests dropped. |
| frontend-design | anthropics/skills @ c82f95b | Apache-2.0 | Markdown only. |
| unslop | theclaymethod/unslop @ 0f4a07f | MIT | Local Python scanners; `wiki_sync.py` (opt-in) reads Wikipedia. Evals dropped. |
| design-taste-frontend | Leonxlnx/taste-skill @ 952435f | MIT | Node checker scripts + 38 MB assets; Stop hook gates only during an active build. |
| in-your-own-words | cursor/plugins (pstack) @ 517abfc | MIT | Changed: allowed automatic use (upstream was slash-command only). |
| 46 marketing skills (ab-testing … video) | coreyhaines31/marketingskills @ 913b902 | MIT | Evals dropped. Some reference paid tools: ask before using any. |
| grill-me, grilling | mattpocock/skills @ 0cf239c | MIT | Markdown only. Changed: grill-me allowed automatic use (upstream was slash-command only) and its description names customer software intake. |
| brainstorming, writing-plans, executing-plans, dispatching-parallel-agents, test-driven-development, systematic-debugging, verification-before-completion, requesting-code-review, receiving-code-review, finishing-a-development-branch | obra/superpowers v7.1.0 (copied Dec 16 from the installed plugin) | MIT | Markdown plus brainstorming's opt-in local preview server and two debugging helper scripts. |
| 36 social skills (brand-profile, voice-builder, nano-banana, image-prompt, thumbnail-design, caption-writer, captions-and-clipping, scheduling-and-queue, ...) | social-media-skills/skills v1.0.1 (Frank Heijdenrijk) | MIT | Evals dropped. They assume WoopSocial: we use Buffer (see CLAUDE.md). Skip ideogram/flux/video-gen steps. |
| brand-review, email-sequence, draft-content, performance-report | anthropics knowledge-work-plugins, marketing v1.2.0 | Apache-2.0 | Markdown only. |
| system-design, documentation, code-review | anthropics knowledge-work-plugins, engineering v1.2.1 | Apache-2.0 | Markdown only. |
| humanizer | blader/humanizer v3.1.0 | MIT | SKILL.md only. |

Prompt names with no published skill, mapped (Dec 16): lead-finder -> prospecting; seo-ai-visibility -> ai-search-optimization + ai-seo; proposal-builder -> sales-enablement + offers; outreach-composer -> cold-email; report-builder -> performance-report.

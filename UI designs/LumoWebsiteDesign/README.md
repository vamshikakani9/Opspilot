# Lumo website: design notes for Claude Code

Lumo is a fictional AI smart-glasses brand for the OpsPilot demo. The website is a separate app. It shows no OpsPilot branding.

## Files
- Lumo Home - Flagship.html / .png: the home page (source of truth for style)
- Lumo Help Article.html / .png: a help article page (breadcrumbs, feedback, raise a ticket)
Other pages (help centre, sign in, create account, raise a ticket, my tickets) are not designed; build them in the same style.

## Style
- Fonts: Inter Tight (body and headings, 400–800), Instrument Serif italic for accent words in headlines
- Colours: dark #07080B, panel #12141A, cream #F2F0EA, white #FFFFFF, ink #0B0C10, muted #4E525C (on cream) / #A9AEB9 (on dark), accent lime #CCFF4D (hover #E4FF94)
- Shapes: pill buttons (999px), cards 20–28px radius, floating glass nav bar (blurred, sticky)
- Rhythm: sections alternate dark and cream; big headlines (76–148px, tight letter-spacing)
- Text contrast at least 4.5:1, a visible focus ring, real buttons, links and labels

## Behaviour on the home page
- Hero language buttons (Spanish, Japanese, French, Hindi) change the translation card text
- Plans: Monthly/Yearly switch changes the AI Pro price label
- "Ask Lumo support": question chips show an answer from the help articles, with a Raise a ticket button
- The marquee stops for reduced motion
- Grey boxes are photo placeholders: keep them as image slots

## Placeholders
[PRICE], [MONTHLY PRICE], [YEARLY PRICE], [HRS], [DATE] stay as placeholders. Don't invent numbers.
No testimonials or reviews (they would be fake).

## Pages to build
Home, Help centre, Help article, Sign in, Create account, Raise a ticket, My tickets (list and detail with replies and "Still need help?" on AI answers).
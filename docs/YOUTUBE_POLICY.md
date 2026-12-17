# YouTube AI-generated video and channel automation safety guidelines (PERMANENT)

Owner rule, Dec 16 2026: "enforce this rule as permanent and never changing throughout the life time of
this automation system, auto update if YouTube changes any of the policies."

How "auto update" works: `.github/workflows/policy-watch.yml` checks YouTube's official policy pages every
Monday (07:00 SAST). If a page changes, it opens a `policy-change` issue with the diff and a proposed
update to these rules and the gates. **Rules are never changed without the owner's approval.** An approved
update adds to or tightens these rules; nothing here is ever loosened automatically.

## How each section is enforced

| # | Section | Enforcement in the pipeline |
|---|---|---|
| Y1 | Altered or synthetic content disclosure | `containsSyntheticMedia: true` + `synthetic_content_disclosure: TRUE` on every upload (publish refuses otherwise), AI line first in every description, burned-in on-screen label. Our clips are photoreal reconstructions of wildlife events that did not happen, so disclosure is ALWAYS on, even though the owner's own cloned voice alone would not need it. The pipeline never strips C2PA Content Credentials from source files; current free generators (SDXL-Lightning, Wan) emit none, and any future source that does must keep it. |
| Y2 | Inauthentic content (mass-produced, templated) | Originality + 6-gram template gates vs every past script; unique thumbnails/frames/titles (perceptual hashes); per-episode outline, framework and thesis; runtime-variety warning when within 10 s of a recent episode; music/ambience chosen per beat; no looping overlays; 2 long videos a week only. |
| Y3 | Reused content | No third-party clips at all (N1). Stock limited to CC0/public domain and only to illustrate a specific script line; every asset's licence is logged and checked by the render gate; model licences listed in docs/LIMITS.md. |
| Y4 | YMYL and fake news | Wildlife-only topics; YMYL/fake-news lexicon gate on narration, titles, thumbnail text and description; no AI persona or presenter. |
| Y5 | Privacy, likeness, impersonation | The only voice is the owner's own (recordings or consented clone). Likeness lexicon gate on scripts, descriptions and every shot prompt; shot prompts never depict identifiable people. |
| Y6 | Spam, deception, metadata | Fixed schedule (Wed + Sat long, Thu + Sun Shorts); N9 clickbait gate (titles/thumbnails only promise what is in the script); N10 metadata gate; no bots for views/likes/subs; the pipeline has no comment-reply functions; one channel only. |
| Y7 | Advertiser-friendly, no shock | Gore lexicon (N5) on scripts, prompts, titles and thumbnails; profanity lexicon gate; not made for kids (no kids targeting). |
| Y8 | API and automation security | Official YouTube Data/Analytics/Reporting APIs with OAuth only; no headless browsers or scrapers (test); owner approval label + checklist before every upload, including checks for AI artifacts (extra limbs, distorted faces, garbled text) and factual errors. |

## Full text as given by the owner

YOUTUBE AI-GENERATED VIDEO AND CHANNEL AUTOMATION SAFETY GUIDELINES

1. ALTERED OR SYNTHETIC CONTENT DISCLOSURE (MANDATORY LABELING)

* You must enable the "Altered or synthetic content" (AI use) setting in YouTube Studio whenever your video contains realistic AI-generated or meaningfully altered media that a viewer could mistake for real people, places, or events.
* You must disclose if AI makes a real person appear to say or do something they did not do (including face swaps and voice cloning of another person).
* You must disclose if AI alters footage of a real event or real location to make it appear different from reality.
* You must disclose if AI generates realistic scenes of events that never happened (for example, photorealistic wildlife encounters that did not occur, fake natural disasters, or fabricated historical footage).
* You must disclose if AI-generated music is the main focus of the video.
* You do NOT need to disclose AI used strictly for productivity and behind-the-scenes assistance, such as brainstorming topics, writing outlines or scripts, generating titles/descriptions, creating thumbnails, generating automatic captions, or translating text.
* You do NOT need to disclose clearly unrealistic or stylized content (such as 2D/3D cartoons, obvious animation, or fantasy visuals that cannot be mistaken for reality).
* You do NOT need to disclose inconsequential technical enhancements (such as 4K upscaling, color grading, lighting adjustments, background blur, noise reduction, audio cleanup, or beauty filters).
* You do NOT need to disclose using a synthetic clone of your own voice for narration.
* Do not strip C2PA Content Credentials metadata from AI-generated files if your pipeline produces them; YouTube reads C2PA metadata to verify content origins.
* Never repeatedly omit required AI disclosures; YouTube automatically detects unlabeled photorealistic AI and applies non-removable labels, and repeated non-disclosure leads to video removal or suspension from the YouTube Partner Program (YPP).

2. INAUTHENTIC CONTENT POLICY (ANTI-MASS PRODUCTION AND REPETITION)

* YouTube strictly prohibits monetization of "Inauthentic Content" (updated from "Repetitious Content"), which covers mass-produced, templated, or repetitive videos lacking original human creative input.
* Never use identical video templates, identical script structures, or identical visual formats across uploads where only a few words, names, or clips are swapped out.
* Never upload raw, unedited AI video generations stitched together with generic background music and no narrative arc, research, or original commentary.
* Never upload automated slideshows of static images or stock footage accompanied by generic text-to-speech narration with no unique analysis.
* Never use automated scripts to scrape and read third-party text verbatim (such as Reddit threads, news articles, Wikipedia pages, or social media feeds) without adding substantial original insight, critique, or storytelling.
* Never rely on repetitive background loops (such as identical rain, firefly, or snow overlays), identical video lengths across every upload, or repetitive glowing auto-captions as a substitute for real visual editing.
* Ensure every video delivers standalone educational or entertainment value—a clear story, researched facts, a unique angle, or genuine analysis—rather than filler designed solely to farm watch time.
* Vary pacing, visual composition, music selection, and narrative hooks from video to video so automated detection systems do not classify your channel as a content farm.

3. REUSED CONTENT POLICY (COPYRIGHT AND THIRD-PARTY MEDIA)

* Even if third-party footage, public domain clips, or Creative Commons media is copyright-free, you cannot monetize it on YouTube unless you transform it significantly.
* Never upload compilations of other creators' clips, raw public domain documentaries, or unedited wildlife/archival footage without adding original voiceover commentary, educational context, or transformative editing.
* Verify commercial usage rights and licensing terms for every AI model, stock library, music track, and sound effect used in your automation pipeline.
* Do not rely on automated "fair use" claims; every third-party clip used must directly illustrate a specific point in your original script.

4. PROHIBITED AI PERSONAS AND SENSITIVE TOPICS (YMYL)

* Never use AI-generated avatars, synthetic experts, or automated personas to give medical, health, legal, financial, or political advice.
* Never generate AI content depicting fake news events, fabricated emergencies, fake celebrity deaths, or manipulated election/civic information.
* Expect stricter scrutiny and prominent on-player warning labels if your content touches health, finance, news, or politics.

5. PRIVACY, LIKENESS, AND IMPERSONATION RULES

* Never clone, synthesize, or simulate the face or voice of a real identifiable person (living or deceased, public figure or private individual) without explicit legal consent.
* Under YouTube's privacy rules, any identifiable individual can request the removal of AI-generated content simulating their face or voice, which can result in strikes or channel penalties.
* Never use AI-generated likenesses of celebrities, experts, or public figures to imply false endorsements, promotions, or statements.

6. SPAM, DECEPTIVE PRACTICES, AND METADATA INTEGRITY

* Never upload at spam-like frequencies (such as dozens of near-identical automated uploads per day).
* Never use AI-generated thumbnails or titles that misrepresent what actually happens in the video (clickbait).
* Ensure titles, descriptions, and tags accurately describe the video content; never stuff irrelevant trending keywords or tags into descriptions.
* Never use bots or automation tools to artificially inflate views, watch hours, likes, subscribers, or engagement.
* Never use bots to auto-post repetitive, templated, or AI-generated replies to comments across your videos or other channels, as YouTube flags automated comment patterns as spam.
* Never run multiple channels uploading identical or slightly modified versions of the same automated videos.

7. UNSATISFYING, SHOCK, AND ADVERTISER-FRIENDLY GUIDELINES

* Never generate shock-value AI clips (such as graphic violence, realistic animal cruelty, gore, or distressing fake accidents) designed to manipulate clicks or retention.
* Ensure all AI-generated visuals, scripts, and audio adhere to YouTube's Advertiser-Friendly Content Guidelines (avoiding profanity in the first 30 seconds, sexually suggestive imagery, self-harm themes, hate speech, or dangerous acts) so videos are not limited to yellow dollar signs.
* If automating content aimed at children, comply strictly with COPPA and YouTube's Made for Kids quality principles (no low-effort, disturbing, or overly commercialized automated kids' videos).

8. ACCOUNT AND API AUTOMATION SECURITY

* Only connect to YouTube via official, authorized YouTube Data API v3 integrations or verified publishing platforms; never use headless browsers, credential-sharing bots, or unauthorized scrapers that violate YouTube's Terms of Service.
* Maintain human-in-the-loop quality review before publishing to catch AI hallucinations, visual artifacts (extra limbs, distorted faces, garbled text), factual errors, or policy triggers before they reach YouTube's automated reviewers.

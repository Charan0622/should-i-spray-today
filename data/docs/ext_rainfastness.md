---
title: Rainfastness and rain after application (extension guidance)
source_type: extension_guidance
source_url: https://agcrops.osu.edu/newsletter/corn-newsletter/2016-11/rainfastness-fungicides-wheat
retrieved: 2026-11-17
note: "Paraphrased for prototype — verify against the official label."
---

# Rainfastness — extension guidance

Sources: Ohio State University C.O.R.N. Newsletter 2016-11, "Rainfastness of Fungicides in Wheat" (Pierce Paul); Michigan State University Weed Control Guide (E-434) rain-free period table (https://www.canr.msu.edu/weeds/extension/2025-Weed-Guide/2025_Weed_Guide_Web_Table11.pdf); NC State Peanut Notes No. 213 (2025); NWS forecast FAQ (https://www.weather.gov/ffc/pop).

## What rainfastness means

Rainfastness is the time needed between an application and a rain event for the product to stay as effective as it would be with no rain (OSU). Rain too soon after spraying can wash product off leaves or dilute it. The information is often vague or missing from labels. Some say "rainfast once dry", others give anywhere from 15 minutes to several hours.

## Typical rain-free periods

- Fungicides: in OSU research on Prosaro in wheat, rainfastness was about 15 minutes on a dry canopy and an hour or more on a wet canopy. The practical advice was to apply at least an hour before rain if possible. Systemic fungicides generally need a shorter rain-free period than contact (protectant) fungicides. NC State's peanut guidance says a few rain-free hours after application usually means efficacy is not compromised.
- Herbicides: MSU's weed guide lists rain-free periods for each postemergence herbicide. Many need about 1 hour, others 4 hours or more (for example, Roundup PowerMAX 3 and Enlist One both state 4 hours).
- Some labels add runoff rules that look further ahead. Enlist One must be applied at least 48 hours before forecast rain, and Entrust SC advises spraying when no rain is predicted for 24 hours.

## When the label gives no number

If the label gives no rainfast period, the product should at least have dried completely before rain. Contact and copper fungicides may need re-application after heavy rain, which is why their labels call for shorter intervals in wet weather.

## Interpreting rain probability for spray decisions

The NWS defines probability of precipitation (PoP) as the probability that a given forecast point will get at least 0.01 inch of rain in the forecast period. A 40% PoP means a 40% chance of measurable rain at your location. It does not mean rain 40% of the time, or over 40% of the area. For this prototype, a forecast hour with PoP of 40% or higher inside the required rain-free window is treated as "rain expected", and the window is considered unsafe. The 40% cutoff is a project assumption, not an NWS or extension rule. Lower-PoP hours are flagged as uncertain rather than safe.

## Prototype default rain-free period

When a product label gives no rain-free period, this prototype uses a general default of 2 hours without rain after application. This is a project assumption, based on the extension findings above that many systemic products are rainfast within about 1 to 2 hours. Label values (for example 4 hours or 48 hours) always override it.

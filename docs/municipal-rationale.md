---
title: Cloud provider rationale (Municipality of Breda)
nav_order: 4
---

# Why Amazon Web Services — a note for the Municipality of Breda

*For a policy officer. No technical background assumed.*

AirBreda checks whether traffic on the A27 near Breda is linked to poorer air quality nearby. To do that it
collects two public data sources every few minutes — air measurements from the RIVM and traffic counts
from the national road-data service NDW — stores them, and shows the result on a web page. Instead of
buying and maintaining our own server to do this around the clock, we rent computing power and storage
from Amazon Web Services (AWS), one of the largest suppliers of such services.

**What AWS gives us.** We pay only for what we use, by the hour. For one motorway junction the system costs
roughly €25 per month at normal prices, and nothing during the first months thanks to AWS's free
starter allowance. If the municipality wants to monitor ten or fifty junctions, we can add capacity in
minutes rather than buying hardware. AWS keeps copies of our stored data in several separate buildings,
so a fire or power failure in one of them does not lose it.

**Why it is appropriate for a Dutch public body.** All data is stored in AWS's Stockholm (Sweden) region, inside the
European Union, so it falls under European privacy law (GDPR). The data itself is already public and
contains no personal information — no licence plates, no names, no locations of individuals — which keeps
the privacy risk low. Access is locked down: only the AirBreda server can read or write the stored files,
and the database cannot be reached from the internet at all. AWS holds the international security
certifications (such as ISO 27001) that public-sector procurement usually asks for. Because AWS is an American company, the municipality's
legal team should confirm that this is acceptable under its own cloud policy; for public, non-personal
data this is normally straightforward.

**What we would lose by switching.** We have deliberately built AirBreda from standard parts — an ordinary
database, ordinary files and standard software packages — so it is not tied to Amazon. Moving to another
supplier such as Microsoft Azure would take an estimated few days of work and some re-testing, not a
rebuild. We would lose the time spent on that move, the setup and experience we already have, and, during
the switch, a short interruption of data collection: traffic counts that are not collected at the moment
they are published cannot be recovered later.

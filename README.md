# How far can you walk in Kathmandu Valley?

An interactive map that shows which streets you can reach on foot in 5 to 30 minutes from any point in Kathmandu Valley. Pick who is walking (average, child, carrying a load, older adult, wheelchair) or set your own speed, and choose whether hills, stairs and waits at big-road crossings count.

## Credit

The idea comes from Milan Janosov's [Fifteen Minutes](https://fifteen-minutes.pages.dev) map of Budapest ([his write-up](https://milanjanosov.substack.com/p/how-far-can-you-really-walk-in-15)). This is a separate build with its own code and data processing; no code was copied from his project.

## Data

- Base map: [OpenFreeMap](https://openfreemap.org), © [OpenMapTiles](https://www.openmaptiles.org/), data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors.
- Walking network: OpenStreetMap via [Overture Maps](https://overturemaps.org) transportation segments (ODbL).
- Elevation: Copernicus DEM GLO-30 © DLR e.V. 2010–2014 and © Airbus 2014–2018, provided under COPERNICUS by the EU and ESA.
- Map rendering: [MapLibre GL JS](https://maplibre.org).

## How it works

`build/` downloads Overture road segments and the Copernicus elevation tile, splits roads at intersections, and stores each street piece with its length and a hill-adjusted length in each direction (Tobler's hiking function on 25 m samples). The result is `graph.bin.gz`. The page loads it and runs Dijkstra's algorithm in the browser, so nothing about where you click leaves your device.

It models streets, not people: traffic, crowds, weather and safety are not included.

## Footpaths and walkability (December 2026)

Kathmandu is an ancient, historic city that people come to walk through. This adds what the original map leaves out: whether the street has a footpath.

**In the app**
- **Footpath coverage:** for any start point and time, the share of main roads in reach that have a footpath, have none, or are not checked yet.
- **Only main roads with a footpath:** a switch that leaves out trunk/primary/secondary/tertiary roads known to have no footpath, and reports how much reach you lose (for example Thamel −21%, Tundikhel −10%).
- **Walkability grid:** 500 m squares inside the Ring Road coloured by the footpath share of nearby main roads.
- **Walking speed:** average walker 1.33 m/s (4.8 km/h), the usual planning value (was 1.4 m/s).

**Results so far** (main roads by length)
- Inside the Ring Road: 80% of known main roads have a footpath (primary 96%, secondary 79%, trunk 77%, tertiary 69%).
- Outside the Ring Road: 32% of known main-road length has a footpath.
- HERE walking routes (1,480 routes on a 500 m grid): real routes are 1.32× the straight line; 15 minutes reaches about 900 m, not 1.2 km; worst cells about 520 m.
- 25 of 185 grid cells inside the Ring Road have under 60% footpath coverage, mostly on the north and west edge.

**How the footpath data was made** (`footpath-ai/`)
1. Untagged main roads from OpenStreetMap (Overpass).
2. Up to 3 recent Mapillary street photos within 25 m (60 m fallback) per road.
3. A vision model judges each photo with a strict yes/no/unsure prompt; an answer counts only when 2 photos agree.
4. Hand vetting: 2,030 roads checked on photo review pages, 1,183 with a yes/no answer.
5. The model's "yes on all 3 photos" agreed with hand checks 95% of the time inside the Ring Road but only 69% outside, so model-only tags are no longer uploaded. Its "no" was never used (55% agreement).
6. Results are in OpenStreetMap: changesets [193124521](https://www.openstreetmap.org/changeset/193124521) (947 roads) and [193261638](https://www.openstreetmap.org/changeset/193261638) (262 roads, incl. 17 corrections). Discussion: [OSM forum, Nepal](https://community.openstreetmap.org/t/151287). `footpaths.json` for the app is rebuilt from OSM.

**Models**
- Footpath photos: NVIDIA `nemotron-3.5-super-vl` (free tier). Also tested: Llama 4 Scout on Cloudflare Workers AI (72% agreement), Nemotron Nano Omni on OpenRouter (74%), free Gemma on OpenRouter (provider too busy to answer).
- Bigger vision models were clearly more accurate. Running them locally was not possible on a laptop without a GPU, and free hosted tiers cap requests per day, so the pipeline runs in daily batches.
- Walking baseline: HERE Routing API v8 (pedestrian).

**Tech stack:** Python (standard library only), MapLibre GL JS, Dijkstra in the browser, Overture Maps and OpenStreetMap, Mapillary, Copernicus DEM, HERE Routing, NVIDIA / Cloudflare / OpenRouter model APIs, JOSM for the OSM upload.

**Contribute**
- Check footpaths on the review pages (`footpath-ai/build_review_set.py`) and send the CSV.
- Run the pipeline with your own free keys in `footpath-ai/keys.txt` (never committed): `python footpath-ai/run_all.py`.
- Map footpaths directly in OpenStreetMap (`sidewalk=both/left/right/no`).
- Data files are in `footpath-ai/data/`.

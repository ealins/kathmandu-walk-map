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

It models streets, not people: footpath quality, traffic, crowds, weather and safety are not included.

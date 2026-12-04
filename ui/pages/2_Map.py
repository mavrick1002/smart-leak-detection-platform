import json

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from client import DATA_DIR, get, read_sample, show_banners
from logic import display_confidence, needs_review
from theme import page_header

page_header("Map", "Where the risk sits in the network",
            "Circle size follows priority. Blue pins mark schools, clinics and hospitals.")
show_banners()

queue, _ = get("/api/queue")

m = folium.Map(location=[23.78, 90.39], zoom_start=12)
geo = DATA_DIR / "samples" / "dma_boundaries.geojson"
if geo.exists():
    folium.GeoJson(json.loads(geo.read_text(encoding="utf-8")),
                   style_function=lambda _f: {"color": "#0F6CBD", "weight": 2, "fillColor": "#1C8FD6", "fillOpacity": 0.12},
                   tooltip=folium.GeoJsonTooltip(["dma_id", "name"])).add_to(m)


def color(rank: int, priority: float) -> str:
    if priority < 0.05:
        return "#0E8C84"   # no unusual pattern
    return "#B42318" if rank <= 2 else "#D97706"


for it in queue or []:
    if it.get("lat") is None:
        continue
    conf_value, band, _ = display_confidence(it)
    review = needs_review(it)
    folium.CircleMarker(
        [it["lat"], it["lon"]],
        radius=8 + 14 * it.get("priority_score", 0),
        color=color(it["rank"], it.get("priority_score", 0)),
        fill=True, fill_opacity=0.6,
        dash_array="5" if review else None,
        popup=folium.Popup(f"<b>#{it['rank']} {it['dma_id']}</b><br>{it.get('dma_name', '')}<br>"
                           f"{it.get('headline', '')}<br>priority {it.get('priority_score', 0):.2f} · "
                           f"confidence {conf_value}<br>next: {it.get('next_step_label') or it.get('next_step')}",
                           max_width=280),
    ).add_to(m)

sites = read_sample("critical_sites.csv")
for s in sites.itertuples():
    folium.Marker([s.lat, s.lon], tooltip=f"{s.site_type}: {s.name}",
                  icon=folium.Icon(color="blue", icon="book" if s.site_type == "school" else "plus")).add_to(m)

st_folium(m, height=600, use_container_width=True, returned_objects=[])
st.caption("Circle size = priority; red = top 2, amber = other unusual DMAs, teal = no unusual pattern. "
           "Dashed circle = human review required. Polygons exist for 2 of 8 DMAs; others shown at the centroid. "
           "Blue pins = critical sites.")
if queue:
    st.dataframe(pd.DataFrame([{"rank": i["rank"], "dma_id": i["dma_id"], "priority": i.get("priority_score"),
                                "confidence": display_confidence(i)[0], "review": needs_review(i),
                                "headline": i.get("headline")} for i in sorted(queue, key=lambda i: i["rank"])]),
                 hide_index=True, use_container_width=True)

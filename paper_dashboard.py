"""Standalone lightweight dashboard; run alongside worker, read-only account."""
import streamlit as st
from paper_ui import render
from continuous_tracker_ui import render as render_tracker
st.set_page_config(page_title='Survival100 | Pre-Pump Tracker',layout='wide')
st.title('Survival 100 · Pre-Pump Tracker')
@st.fragment(run_every=15)
def dashboard():
    render()
    st.divider()
    render_tracker()
dashboard()

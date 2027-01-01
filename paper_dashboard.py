"""Compact read-only V13 dashboard; run alongside the worker."""
import streamlit as st
from paper_ui import render
st.set_page_config(page_title='Survival100 V15 Adaptive',layout='wide')
@st.fragment(run_every=15)
def dashboard():
    render()
dashboard()

"""View models: plain data and plain text the UIs draw (no Streamlit, no store).

Services read the library and call these builders; a UI only draws what they
return and adds its own markup (escaping, bold, badges). No view module imports
the ``services`` façade: the façade imports the views, so that would be circular.
"""

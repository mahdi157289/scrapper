import streamlit as st
import json
import pandas as pd
import os
import re

st.set_page_config(page_title="Scraper Dashboard", layout="wide")

st.title("🛡️ Scraper Results Dashboard")

# Sidebar
st.sidebar.header("Configuration")
if st.sidebar.button("Refresh Data"):
    st.cache_data.clear()
    st.rerun()

output_dir = "output"
if not os.path.exists(output_dir):
    st.error(f"Output directory '{output_dir}' not found.")
    st.stop()

# --- Data Loading Logic ---
@st.cache_data
def load_all_data():
    all_products = []
    if not os.path.exists(output_dir):
        return pd.DataFrame()
        
    files = [f for f in os.listdir(output_dir) if f.endswith(".json")]
    files.sort(reverse=True)
    
    for filename in files:
        path = os.path.join(output_dir, filename)
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                
            source = data.get("metadata", {}).get("source", filename)
            # If partial file, label it
            if "partial" in filename or data.get("partial"):
                source += " (Partial)"
            
            prods = data.get("products", [])
            for p in prods:
                p["_source"] = source
                p["_filename"] = filename
                all_products.append(p)
        except Exception as e:
            print(f"Error loading {filename}: {e}")
            
    return pd.DataFrame(all_products)

# --- Verification Section Logic ---
def load_verification_report():
    report_path = os.path.join("verification_proofs", "verification_report.md")
    if not os.path.exists(report_path):
        return None
    
    with open(report_path, "r", encoding="utf-8") as f:
        content = f.read()
    
    # Simple markdown table parser
    lines = content.split('\n')
    table_lines = [l for l in lines if l.strip().startswith('|')]
    if len(table_lines) < 3:
        return None
        
    # Headers
    headers = [c.strip() for c in table_lines[0].split('|') if c.strip()]
    
    data = []
    for line in table_lines[2:]: # Skip header and separator
        cols = [c.strip() for c in line.split('|') if c.strip()]
        if len(cols) == len(headers):
            row = dict(zip(headers, cols))
            # Extract image filename from markdown link [View](filename.png)
            match = re.search(r'\((.*?)\)', row.get('Screenshot', ''))
            if match:
                row['ScreenshotPath'] = os.path.join("verification_proofs", match.group(1))
            else:
                row['ScreenshotPath'] = None
            data.append(row)
            
    return pd.DataFrame(data)

# Load data once
df = load_all_data()

# Tabs
tab1, tab2 = st.tabs(["📊 Scraper Data", "✅ Verification Results"])

with tab2:
    st.header("Visual Verification")
    st.markdown("This section compares the scraped data against a visual check of the websites.")
    
    v_df = load_verification_report()
    if v_df is not None and not v_df.empty:
        # Display table
        st.dataframe(
            v_df[['Brand', 'Source', 'Count']],
            use_container_width=True,
            hide_index=True
        )
        
        # Screenshot viewer
        st.subheader("Screenshot Viewer")
        selected_brand_v = st.selectbox("Select Brand to View Screenshot", v_df['Brand'].unique())
        
        if selected_brand_v:
            row = v_df[v_df['Brand'] == selected_brand_v].iloc[0]
            st.write(f"**{row['Brand']}** ({row['Source']}) - Count: {row['Count']}")
            if row['ScreenshotPath'] and os.path.exists(row['ScreenshotPath']):
                st.image(row['ScreenshotPath'], caption=f"Screenshot of {row['Brand']}")
            else:
                st.warning("Screenshot not found.")
    else:
        st.info("No verification report found. Run 'visual_verification.py' to generate one.")

with tab1:
    if df.empty:
        st.warning("No product data found in output directory.")
    else:
        # Sidebar Filters
        st.sidebar.subheader("Filters")
        sources = ["All"] + sorted(df["_source"].unique().tolist())
        selected_source = st.sidebar.selectbox("Filter by Source", sources)
        
        brands = ["All"] + sorted(df["brandCanonical"].dropna().unique().tolist()) if "brandCanonical" in df.columns else []
        selected_brand = st.sidebar.selectbox("Filter by Brand", brands)
        
        # Apply filters
        filtered_df = df.copy()
        if selected_source != "All":
            filtered_df = filtered_df[filtered_df["_source"] == selected_source]
        if selected_brand != "All":
            filtered_df = filtered_df[filtered_df["brandCanonical"] == selected_brand]
        
        # Display Metrics
        st.header("📊 Overview")
        c1, c2, c3 = st.columns(3)
        with c1:
            st.metric("Total Products", len(filtered_df))
        with c2:
            st.metric("Sources", len(filtered_df["_source"].unique()))
        with c3:
            st.metric("Brands", len(filtered_df["brandCanonical"].unique()) if "brandCanonical" in filtered_df.columns else 0)
        
        # Brand Statistics
        st.subheader("📈 Products per Brand")
        if not filtered_df.empty:
            brand_col = "brandCanonical" if "brandCanonical" in filtered_df.columns else "brand"
            if brand_col in filtered_df.columns:
                brand_counts = filtered_df[brand_col].fillna("Unknown").value_counts().reset_index()
                brand_counts.columns = ["Brand", "Count"]
                
                c1, c2 = st.columns([2, 1])
                with c1:
                    st.bar_chart(brand_counts.set_index("Brand"))
                with c2:
                    st.dataframe(
                        brand_counts,
                        use_container_width=True,
                        hide_index=True,
                        column_config={
                            "Brand": "Brand Name",
                            "Count": st.column_config.ProgressColumn(
                                "Count",
                                format="%d",
                                min_value=0,
                                max_value=int(brand_counts["Count"].max()),
                            ),
                        }
                    )
        
        # Main Table
        st.header("📋 Product List")
        st.write("Click on a row to view details.")
        
        # Configure columns for display (hide internal fields, massive text)
        display_cols = [c for c in filtered_df.columns if c not in ["description", "images", "flavors", "parfum", "_filename"]]
        # Ensure title and brand are first
        priority_cols = ["title", "brandCanonical", "newPrice", "oldPrice", "_source"]
        display_cols = priority_cols + [c for c in display_cols if c not in priority_cols]
        
        event = st.dataframe(
            filtered_df[display_cols],
            use_container_width=True,
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row"
        )
        
        # Product Details Section
        st.header("🔍 Product Details")
        
        selected_row_index = None
        if event.selection and event.selection.rows:
            selected_row_index = event.selection.rows[0]
            
        if selected_row_index is not None:
            # Get the actual row from the filtered dataframe
            product_row = filtered_df.iloc[selected_row_index]
            
            c1, c2 = st.columns([1, 2])
            
            with c1:
                # Show primary image
                img_url = product_row.get("primaryImage")
                if not img_url or pd.isna(img_url):
                    imgs = product_row.get("images")
                    if isinstance(imgs, list) and len(imgs) > 0:
                        img_url = imgs[0]
                
                if img_url and not pd.isna(img_url):
                    try:
                        st.image(img_url, width=300)
                    except:
                        st.error("Failed to load image")
                else:
                    st.info("No Image Available")
                    
            with c2:
                st.subheader(product_row.get("title", "No Title"))
                st.caption(f"Source: {product_row.get('_source')}")
                
                b = product_row.get("brandCanonical")
                if pd.isna(b): b = product_row.get("brand")
                st.write(f"**Brand:** {b}")
                
                ref = product_row.get("reference")
                if not pd.isna(ref):
                     st.write(f"**Reference:** {ref}")
                
                op = product_row.get("oldPrice")
                np = product_row.get("newPrice")
                
                price_str = ""
                if not pd.isna(op):
                    price_str += f"<s>{op}</s> "
                if not pd.isna(np):
                    price_str += f"**{np}**"
                
                if price_str:
                    st.write(f"**Price:** {price_str}", unsafe_allow_html=True)
                    
                # Flavors/Parfum
                flavors = product_row.get("flavors")
                if pd.isna(flavors): flavors = product_row.get("parfum")
                if not pd.isna(flavors) and flavors:
                    st.write("**Flavors/Parfum:**")
                    st.write(flavors)
                    
                # Description
                desc = product_row.get("description")
                if not pd.isna(desc):
                    with st.expander("Description", expanded=True):
                        st.write(desc)
                        
                # All Images
                imgs = product_row.get("images")
                if isinstance(imgs, list) and len(imgs) > 0:
                    with st.expander("All Images"):
                        st.image(imgs, width=100)
        else:
            st.info("👈 Select a product from the table above to see details.")

import streamlit as st
import pandas as pd
import io
import csv
# Import the backend logic from your engine.py file
from engine import load_arriving_containers, load_yard_environment, Yard, DPSO, reshuffle_cost, total_distance

# ==========================================
# 1. PAGE CONFIGURATION
# ==========================================
st.set_page_config(page_title="Port Placement Optimizer", layout="wide")

st.title("🚢 Port Container Placement Optimizer")
st.markdown("Welcome to the DPSO-based container yard management system. Use the sidebar to configure your port.")

# ==========================================
# 2. SIDEBAR: ARRIVALS & MODE SELECTION
# ==========================================
st.sidebar.header("1. Arriving Shipment")
uploaded_arrivals = st.sidebar.file_uploader("Upload arrived_containers.csv", type=['csv'])

st.sidebar.header("2. Yard Configuration")
mode = st.sidebar.radio("Yard Setup Mode", ["Load Existing CSV", "Empty Yard", "Generate Template"])

uploaded_initial = None
n_blocks = 0
stacks_per_block = 0
levels_per_block = 0
block_configs = []

# ==========================================
# 3. SIDEBAR: DYNAMIC INPUTS
# ==========================================
if mode == "Load Existing CSV":
    uploaded_initial = st.sidebar.file_uploader("Upload initial_state.csv", type=['csv'])

elif mode in ["Empty Yard", "Generate Template"]:
    st.sidebar.markdown("---")
    st.sidebar.subheader("Yard Dimensions")
    n_blocks = st.sidebar.number_input("Number of Blocks", min_value=1, value=5, step=1)
    stacks_per_block = st.sidebar.number_input("Stacks per Block", min_value=1, value=20, step=1)
    levels_per_block = st.sidebar.number_input("Levels (Tiers) per Block", min_value=1, value=4, step=1)

    st.sidebar.subheader("Block Specifics")
    for i in range(n_blocks):
        with st.sidebar.expander(f"Block {i} Settings"):
            dist = st.number_input(f"Distance to Quayside", min_value=0.0, value=10.0 + (i * 5), step=1.0,
                                   key=f"dist_{i}")
            b_type = st.selectbox(f"Type", ["standard", "reefer", "hazardous"], key=f"type_{i}")
            block_configs.append({"dist": dist, "type": b_type})

# ==========================================
# 4. SIDEBAR: EXECUTION SETTINGS
# ==========================================
st.sidebar.subheader("3. Execution Settings")

# 4a. Force Placement Checkbox
force_placement = False
if mode != "Generate Template":
    force_placement = st.sidebar.checkbox("⚠️ Force placement if yard is full")

# 4b. Advanced Settings Expander (Directly under the checkbox)
with st.sidebar.expander("⚙️ Advanced Settings"):
    st.markdown("Adjust algorithm and fitness parameters:")
    user_particles = st.number_input("Number of Particles", min_value=10, max_value=200, value=50, step=10)
    user_iterations = st.number_input("Number of Iterations", min_value=10, max_value=500, value=100, step=10)

    st.markdown("---")
    st.markdown("**Fitness Weights (Must equal 1.0)**")
    # We only let them slide w1. w2 is forced to be the remainder!
    user_w1 = st.slider("Weight: Reshuffles (w1)", min_value=0.0, max_value=1.0, value=0.7, step=0.05)
    user_w2 = round(1.0 - user_w1, 2)
    st.info(f"Weight: Distance (w2) is automatically set to: **{user_w2}**")

# 4c. Execution Button (At the very bottom)
st.sidebar.markdown("---")
if mode == "Generate Template":
    run_btn = st.sidebar.button("Generate Template CSV", type="primary", use_container_width=True)
else:
    run_btn = st.sidebar.button("🚀 Run Optimization", type="primary", use_container_width=True)


# ==========================================
# HELPER FUNCTIONS FOR VISUALS & DOWNLOADS
# ==========================================
@st.fragment
def display_yard_visually(yard, new_container_ids):
    st.subheader("📦 Final Yard Layout")

    tabs = st.tabs([f"Block {b} ({yard.BLOCK_TYPES[b]})" for b in range(yard.BLOCKS)])

    for b in range(yard.BLOCKS):
        with tabs[b]:
            block_data = []

            for l in reversed(range(yard.LEVELS)):
                level_row = []
                for s in range(yard.STACKS):
                    container = yard.grid[b][s][l]
                    if container:
                        level_row.append(f"C{container.id}")
                    else:
                        level_row.append("Empty")
                block_data.append(level_row)

            df = pd.DataFrame(block_data,
                              columns=[f"S{s}" for s in range(yard.STACKS)],
                              index=[f"L{l}" for l in reversed(range(yard.LEVELS))])

            def highlight_new_containers(val):
                if val in new_container_ids:
                    return 'background-color: #ffcccc; color: #990000; font-weight: bold;'
                elif val == "Empty":
                    return 'color: transparent;'
                else:
                    return ''

            styled_df = df.style.map(highlight_new_containers) if hasattr(df.style, "map") else df.style.applymap(
                highlight_new_containers)
            st.dataframe(styled_df, use_container_width=True)


def generate_csv_string(yard):
    output = io.StringIO()
    keys = ["block_id", "block_type", "distance", "stack", "level", "container_id", "departure"]
    writer = csv.DictWriter(output, fieldnames=keys)
    writer.writeheader()

    for b in range(yard.BLOCKS):
        for s in range(yard.STACKS):
            for l in range(yard.LEVELS):
                container = yard.grid[b][s][l]
                c_id = container.id if container else ""
                c_dep = container.departure if container else ""
                writer.writerow({
                    "block_id": b, "block_type": yard.BLOCK_TYPES[b], "distance": yard.BLOCK_DISTANCES[b],
                    "stack": s, "level": l, "container_id": c_id, "departure": c_dep
                })
    return output.getvalue()


def generate_unplaced_csv_string(unplaced_containers):
    output = io.StringIO()
    keys = ["id", "type", "departure"]
    writer = csv.DictWriter(output, fieldnames=keys)
    writer.writeheader()

    for c in unplaced_containers:
        writer.writerow({
            "id": c.id, "type": c.type, "departure": c.departure
        })
    return output.getvalue()


@st.fragment
def download_yard_fragment(csv_dataa):
    st.download_button(
        label="📥 Download Final Yard State (CSV)",
        data=csv_dataa,
        file_name="final_yard_state.csv",
        mime="text/csv",
        type="primary"
    )


@st.fragment
def download_unplaced_fragment(unplaced_csv_dataa):
    st.download_button(
        label="⚠️ Download Unplaced Containers (CSV)",
        data=unplaced_csv_dataa,
        file_name="unplaced_containers.csv",
        mime="text/csv",
        type="secondary"
    )


# ==========================================
# 5. MAIN PAGE SKELETON
# ==========================================
st.header("Status & Results")

if run_btn:
    if mode == "Generate Template":
        b_dists = [cfg["dist"] for cfg in block_configs]
        b_types = [cfg["type"] for cfg in block_configs]
        template_yard = Yard(n_blocks, b_types, b_dists, stacks=stacks_per_block, levels=levels_per_block)

        csv_data = generate_csv_string(template_yard)
        st.success("Template generated successfully! Click below to download.")
        st.download_button(label="📥 Download 'empty_yard_template.csv'", data=csv_data,
                           file_name="empty_yard_template.csv", mime="text/csv")
        st.stop()

    else:
        if uploaded_arrivals is None:
            st.error("Please upload the 'arrived_containers.csv' file before running.")
            st.stop()

        if mode == "Load Existing CSV" and uploaded_initial is None:
            st.error("Please upload the 'initial_state.csv' file.")
            st.stop()

        try:
            arriving_shipment = load_arriving_containers(uploaded_arrivals)
            init_conts = []

            if mode == "Load Existing CSV":
                n_blocks, b_dists, b_types, init_conts, stacks_per_block, levels_per_block = load_yard_environment(
                    uploaded_initial)
            else:
                b_dists = [cfg["dist"] for cfg in block_configs]
                b_types = [cfg["type"] for cfg in block_configs]

        except ValueError as e:
            st.error(f"❌ File Format Error: {e}")
            st.info("Please ensure you uploaded the correct CSV file with the proper column headers.")
            st.stop()

        base_yard = Yard(n_blocks, b_types, b_dists, stacks=stacks_per_block, levels=levels_per_block)
        for item in init_conts:
            base_yard.grid[item['block']][item['stack']][item['level']] = item['obj']

        initial_reshuffles = reshuffle_cost(base_yard)
        initial_distance = total_distance(base_yard)

        # ==========================================
        # CAPACITY & FORCE PLACEMENT LOGIC (PER TYPE)
        # ==========================================
        total_slots = base_yard.BLOCKS * base_yard.STACKS * base_yard.LEVELS
        occupied_slots = sum(1 for b in base_yard.grid for s in b for l in s if l is not None)
        empty_slots = total_slots - occupied_slots
        num_arriving = len(arriving_shipment)

        st.write(f"**Overall Capacity:** {empty_slots} Empty Slots available for {num_arriving} Arriving Containers.")

        # 1. Count empty slots available for EACH container type
        capacity_per_type = {}
        for b in range(base_yard.BLOCKS):
            b_type = base_yard.BLOCK_TYPES[b]
            empty_in_block = sum(1 for s in base_yard.grid[b] for l in s if l is None)
            capacity_per_type[b_type] = capacity_per_type.get(b_type, 0) + empty_in_block

        # 2. Group arriving containers by type
        arriving_by_type = {}
        for c in arriving_shipment:
            arriving_by_type.setdefault(c.type, []).append(c)

        to_place = []
        leftovers = []
        insufficient_types = []

        # 3. Allocate containers based on specific type capacity
        for c_type, containers in arriving_by_type.items():
            available = capacity_per_type.get(c_type, 0)  # 0 if no blocks of this type exist

            if available < len(containers):
                insufficient_types.append(f"{c_type} (Needs {len(containers)}, Has {available})")
                # Place only what we have room for, push the rest to leftovers
                to_place.extend(containers[:available])
                leftovers.extend(containers[available:])
            else:
                to_place.extend(containers)

        # 4. Handle Force Placement
        if leftovers:
            if not force_placement:
                st.error(f"❌ Insufficient space for specific types: {', '.join(insufficient_types)}")
                st.info(
                    "💡 Tip: Check 'Force placement' in the sidebar to fill the available slots and export the unplaced containers.")
                st.stop()
            else:
                st.warning(
                    f"⚠️ Space is insufficient for: {', '.join(insufficient_types)}. Forcing placement. {len(leftovers)} unplaced containers will be exported.")

        st.success("Space and Type checks passed! Running DPSO...")

        # ==========================================

        # 5. Run Engine
        progress_bar = st.progress(0)
        status_text = st.empty()

        # NOTE: Pass all the dynamic user settings into the engine!
        best_yard = DPSO(
            initial_yard=base_yard,
            arriving_containers=to_place,
            particles=user_particles,
            iterations=user_iterations,
            w1=user_w1,
            w2=user_w2,
            progress_bar=progress_bar,
            status_text=status_text
        )

        status_text.success("Optimization Complete!")

        # 6. Display KPI Metrics
        final_reshuffles = reshuffle_cost(best_yard)
        final_distance = total_distance(best_yard)

        col1, col2, col3 = st.columns(3)
        col1.metric("📌 Initial Reshuffles", initial_reshuffles)
        col2.metric("🔄 Total Reshuffles", final_reshuffles,
                    delta=f"{final_reshuffles - initial_reshuffles} Added",
                    delta_color="inverse")
        col3.metric("📏 Total Distance", f"{final_distance} m",
                    delta=f"{final_distance - initial_distance} m Added",
                    delta_color="inverse")
        st.markdown("---")

        # 7. Visuals
        new_ids_set = {f"C{c.id}" for c in to_place}
        display_yard_visually(best_yard, new_ids_set)
        st.markdown("---")

        # 8. Downloads Section (Handling the extra CSV via Fragments)
        st.subheader("💾 Export Results")

        d_col1, d_col2 = st.columns(2)

        with d_col1:
            csv_data = generate_csv_string(best_yard)
            download_yard_fragment(csv_data)

        with d_col2:
            if leftovers:
                unplaced_csv_data = generate_unplaced_csv_string(leftovers)
                download_unplaced_fragment(unplaced_csv_data)
else:
    st.info("👈 Please configure your yard in the sidebar and click the execute button.")

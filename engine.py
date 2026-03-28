import random
import pandas as pd
import streamlit as st

# ==========================================================
# 1. DATA MODELS (Classes)
# ==========================================================

class Container:
    """Represents a container with type and departure time."""

    def __init__(self, c_id, ctype, departure):
        self.id = c_id
        self.type = str(ctype).lower().strip()
        self.departure = float(departure)

    def __repr__(self):
        return f"C{self.id}-{self.type[:3]}-{self.departure}"


class Yard:
    """Represents the container yard (3D Grid)."""

    def __init__(self, num_blocks, block_types, block_distances, stacks=20, levels=4):
        self.BLOCKS = num_blocks
        self.BLOCK_TYPES = block_types
        self.BLOCK_DISTANCES = block_distances
        self.STACKS = stacks
        self.LEVELS = levels

        # Create the grid based on actual dimensions
        self.grid = [[[None for _ in range(self.LEVELS)]
                      for _ in range(self.STACKS)]
                     for _ in range(self.BLOCKS)]

    def clone(self):
        new = Yard(self.BLOCKS, self.BLOCK_TYPES, self.BLOCK_DISTANCES, self.STACKS, self.LEVELS)
        for bl in range(self.BLOCKS):
            for s in range(self.STACKS):
                new.grid[bl][s] = self.grid[bl][s][:]
        return new


# ==========================================================
# 2. FILE I/O (Loading for Streamlit)
# ==========================================================
@st.cache_data
def load_arriving_containers(uploaded_file):
    """Reads arriving containers from a Streamlit uploaded file object."""
    containers = []

    try:
        df = pd.read_csv(uploaded_file)

        # --- NEW: Check for required columns ---
        required_cols = {'id', 'type', 'departure'}
        if not required_cols.issubset(set(df.columns)):
            raise ValueError(f"Missing required columns. Expected: {', '.join(required_cols)}")

        for index, row in df.iterrows():
            containers.append(Container(row['id'], row['type'], row['departure']))

    except Exception as e:
        raise ValueError(f"Failed to read arrived containers: {str(e)}")

    return containers

@st.cache_data
def load_yard_environment(uploaded_file):
    """Reads initial yard state from a Streamlit uploaded file object."""
    try:
        df = pd.read_csv(uploaded_file)

        # --- NEW: Check for required columns ---
        required_cols = {'block_id', 'stack', 'level', 'block_type', 'distance'}
        if not required_cols.issubset(set(df.columns)):
            raise ValueError("Initial state CSV is missing required columns (block_id, stack, level, etc).")

        blocks_info = {}
        initial_containers = []

        max_stack_found = int(df['stack'].max())
        max_level_found = int(df['level'].max())

        for index, row in df.iterrows():
            b_id = int(row['block_id'])
            s_id = int(row['stack'])
            l_id = int(row['level'])

            if b_id not in blocks_info:
                blocks_info[b_id] = {
                    'type': str(row['block_type']).lower().strip(),
                    'dist': float(row['distance'])
                }

            if pd.notna(row.get('container_id')) and str(row.get('container_id')).strip() != "":
                c_id_val = str(row['container_id']).strip()
                if c_id_val.endswith('.0'):
                    c_id_val = c_id_val[:-2]

                # Use .get() for departure in case an empty slot has no departure column data
                dep_val = row.get('departure', 0.0)

                initial_containers.append({
                    'block': b_id, 'stack': s_id, 'level': l_id,
                    'obj': Container(c_id_val, row['block_type'], dep_val)
                })

        distances = [blocks_info[d]['dist'] for d in sorted(blocks_info.keys())]
        types = [blocks_info[t]['type'] for t in sorted(blocks_info.keys())]
        num_blocks = len(blocks_info)

        return num_blocks, distances, types, initial_containers, max_stack_found + 1, max_level_found + 1

    except Exception as e:
        raise ValueError(f"Failed to read initial state: {str(e)}")


# ==========================================================
# 3. CONSTRAINTS & OBJECTIVES
# ==========================================================

def place_container(yard, container, block, stack, level):
    if yard.grid[block][stack][level] is not None: return False
    if level > 0 and yard.grid[block][stack][level - 1] is None: return False
    if yard.BLOCK_TYPES[block] != container.type: return False
    yard.grid[block][stack][level] = container
    return True


def reshuffle_cost(yard):
    reshuffles = 0
    for bl in range(yard.BLOCKS):
        for s in range(yard.STACKS):
            for le in range(1, yard.LEVELS):
                upper, lower = yard.grid[bl][s][le], yard.grid[bl][s][le - 1]
                if lower and upper and upper.departure > lower.departure:
                    reshuffles += 1
    return reshuffles


def total_distance(yard):
    distance = 0
    for bl in range(yard.BLOCKS):
        for s in range(yard.STACKS):
            for l in range(yard.LEVELS):
                if yard.grid[bl][s][l]:
                    distance += yard.BLOCK_DISTANCES[bl]
    return distance

# --- MODIFIED: Accepts w1 and w2 explicitly ---
def fitness(yard, w1, w2):
    r, d = reshuffle_cost(yard), total_distance(yard)
    total_placed = sum(1 for b in yard.grid for s in b for l in s if l)
    max_res = yard.BLOCKS * yard.STACKS * (yard.LEVELS - 1)
    max_dist = total_placed * max(yard.BLOCK_DISTANCES) if total_placed > 0 else 1
    return w1 * (r / max_res) + w2 * (d / max_dist)


def get_type_to_blocks(yard):
    type_map = {}
    for j, t in enumerate(yard.BLOCK_TYPES):
        type_map.setdefault(t, []).append(j)
    return type_map


# ==========================================================
# 4. DPSO OPTIMIZATION
# ==========================================================

class Particle:
    # --- MODIFIED: Particle accepts w1 and w2 ---
    def __init__(self, initial_yard, arriving_containers, type_map, w1, w2):
        self.initial_yard = initial_yard
        self.arriving_containers = arriving_containers
        self.type_map = type_map
        self.w1 = w1
        self.w2 = w2
        self.position = self.generate_particle()
        self.best_position = self.position.clone()
        # Pass dynamic weights to fitness
        self.cost = fitness(self.position, self.w1, self.w2)
        self.best_cost = self.cost

    def generate_particle(self):
        yard = self.initial_yard.clone()
        containers = self.arriving_containers.copy()
        random.shuffle(containers)

        for container in containers:
            placed, valid_blocks = False, self.type_map.get(container.type, [])
            if not valid_blocks: continue

            attempts = 0
            while not placed and attempts < 1000:
                block, stack = random.choice(valid_blocks), random.randint(0, yard.STACKS - 1)
                for level in range(yard.LEVELS):
                    if place_container(yard, container, block, stack, level):
                        placed = True
                        break
                attempts += 1
        return yard


def move_particle(pbest, gbest, arriving_containers, initial_yard, type_map, c1=0.4, c2=0.4):
    new_yard = initial_yard.clone()
    containers = arriving_containers.copy()

    containers.sort(key=lambda co: -co.departure)
    # ==========================================
    # O(1) HASH MAP OPTIMIZATION
    # Instead of scanning the 3D grid 10,000 times, we scan it ONCE
    # and map {container_id: (block, stack, level)}
    # ==========================================
    pbest_map = {}
    if pbest:
        pbest_map = {
            pbest.grid[b][s][l].id: (b, s, l)
            for b in range(pbest.BLOCKS)
            for s in range(pbest.STACKS)
            for l in range(pbest.LEVELS)
            if pbest.grid[b][s][l] is not None
        }

    gbest_map = {}
    if gbest:
        gbest_map = {
            gbest.grid[b][s][l].id: (b, s, l)
            for b in range(gbest.BLOCKS)
            for s in range(gbest.STACKS)
            for l in range(gbest.LEVELS)
            if gbest.grid[b][s][l] is not None
        }
    # ==========================================

    for container in containers:
        r, placed = random.random(), False
        source_map = None

        # Decide which memory to follow based on PSO probabilities
        if r < c1:
            source_map = pbest_map
        elif r < c1 + c2:
            source_map = gbest_map

        # FAST LOOKUP: Instant placement attempt using the map
        if source_map and container.id in source_map:
            b, s, l = source_map[container.id]
            if place_container(new_yard, container, b, s, l):
                placed = True

        # If it couldn't be placed (or if it's doing random exploration)
        if not placed:
            valid_blocks = type_map.get(container.type, [])
            attempts = 0
            while not placed and attempts < 100:
                block = random.choice(valid_blocks)
                stack = random.randint(0, new_yard.STACKS - 1)
                for level in range(new_yard.LEVELS):
                    if place_container(new_yard, container, block, stack, level):
                        placed = True
                        break
                attempts += 1

    return new_yard

# --- MODIFIED: DPSO accepts w1 and w2 ---
def DPSO(initial_yard, arriving_containers, particles, iterations, w1, w2, progress_bar=None, status_text=None):
    type_map = get_type_to_blocks(initial_yard)
    # Pass weights to swarm
    swarm = [Particle(initial_yard, arriving_containers, type_map, w1, w2) for _ in range(particles)]
    global_best, global_cost = None, float("inf")

    for p in swarm:
        if p.cost < global_cost:
            global_best, global_cost = p.position.clone(), p.cost

    for it in range(iterations):
        for p in swarm:
            candidate = move_particle(p.best_position, global_best, arriving_containers, initial_yard, type_map)
            p.position = candidate
            # Evaluate using dynamic weights
            cost = fitness(candidate, w1, w2)

            if cost < p.best_cost:
                p.best_position, p.best_cost = candidate.clone(), cost
            if cost < global_cost:
                global_best, global_cost = candidate.clone(), cost

        # UI Hook: Update Streamlit during processing
        if progress_bar is not None:
            progress_bar.progress((it + 1) / iterations)
        if status_text is not None:
            status_text.text(
                f"Iteration {it + 1}/{iterations} | Reshuffles: {reshuffle_cost(global_best)} | Distance: {total_distance(global_best)}")

    return global_best

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import tksheet
import subprocess
import plotly.graph_objects as go
import numpy as np
from scipy.spatial import cKDTree
from utils import *  # Import all functions from utils.py
import webbrowser
import plotly.offline as pyo

DEBUG_MODE = False  # Set to False for normal usage
df_DJI_log = None
df_Skyhub_csv = None
df_GNSS_out = None
sheet = None
# Function to select the first input file with limited formats


def select_file_DJI_log():
    file_path = filedialog.askopenfilename(
        title="Select First DJI Log File",
        filetypes=[("Text Files", "*.txt")]  # Limit formats
    )
    if file_path:
        entry_file_path_DJI_log.delete(0, tk.END)
        entry_file_path_DJI_log.insert(0, file_path)

# Function to select the second input file


def select_file_Skyhub_csv():
    file_path = filedialog.askopenfilename(
        title="Select Skyhub CSV File",
        filetypes=[("CSV Files", "*.csv")]  # Limit formats to CSV
    )
    entry_file_path_Skyhub_csv.delete(0, tk.END)
    entry_file_path_Skyhub_csv.insert(0, file_path)

# Function to select the second input file


def select_file_GNSS_out():
    file_path = filedialog.askopenfilename(
        title="Select GNSS output File",
        filetypes=[("Text Files", "*.txt")]  # Limit formats
    )
    entry_file_GNSS_out.delete(0, tk.END)
    entry_file_GNSS_out.insert(0, file_path)


# Function to load both all files into DataFrames
def load_dfs(input_file_DJI_log, input_file_Skyhub_csv, input_file_GNSS_out, messagebox=None):
    global df_DJI_log, df_Skyhub_csv, df_GNSS_out
    # Load the first CSV
    if os.path.exists(input_file_DJI_log):
        df_DJI_log = pd.read_csv(input_file_DJI_log)
        df_DJI_log['CUSTOM.dateTime'] = pd.to_datetime(
            df_DJI_log['CUSTOM.dateTime'], format='%Y-%m-%dT%H:%M:%S.%fZ', errors='coerce')
        # Calculate seconds since the start of the day
        first_time = df_DJI_log['CUSTOM.dateTime'].iloc[0]
        seconds_at_start = (first_time.hour * 3600 +
                            first_time.minute * 60 +
                            first_time.second +
                            first_time.microsecond / 1e6)
        # using flytime which is more accurate than the timestamp in the logs
        df_DJI_log['seconds_since_start'] = seconds_at_start + \
            df_DJI_log["OSD.flyTime"]
        # Extract the time portion (HH:MM:SS.sss)
        df_DJI_log['Time'] = df_DJI_log['CUSTOM.dateTime'].dt.strftime(
            '%H:%M:%S.%f').str[:-3]  # Keep milliseconds
        df_DJI_log = df_DJI_log[df_DJI_log['OSD.altitude'] != 0]
        df_DJI_log.reset_index(drop=True, inplace=True)
        # Rename column
        df_DJI_log.rename(columns={'OSD.altitude': 'Altitude'}, inplace=True)
        df_DJI_log.rename(columns={'OSD.longitude': 'Longitude'}, inplace=True)
        df_DJI_log.rename(columns={'OSD.latitude': 'Latitude'}, inplace=True)

        # remove useless columns
        df_DJI_log = df_DJI_log[['seconds_since_start',
                                 'Time', 'Longitude', 'Latitude', 'Altitude']]

    else:
        if messagebox:
            messagebox.showerror("Error", "First CSV file not found!")
        else:
            print("First CSV file not found!")
        return

    # Load the second CSV
    if os.path.exists(input_file_Skyhub_csv):
        df_Skyhub_csv = pd.read_csv(input_file_Skyhub_csv)
        df_Skyhub_csv['Elapsed'] = pd.to_datetime(df_Skyhub_csv['Elapsed'], unit='ms')
        df_Skyhub_csv['seconds_since_start'] = (
            df_Skyhub_csv['Elapsed'].dt.hour * 3600 +
            df_Skyhub_csv['Elapsed'].dt.minute * 60 +
            df_Skyhub_csv['Elapsed'].dt.second +
            df_Skyhub_csv['Elapsed'].dt.microsecond / 1e6
        )
        
                
        # Handle different CSV formats
        if 'Longitude RTK' in df_Skyhub_csv.columns:
            # Drop old standard columns if they exist to avoid duplicates
            for col in ['Longitude', 'Latitude', 'Altitude']:
                if col in df_Skyhub_csv.columns:
                    df_Skyhub_csv.drop(columns=col, inplace=True)
            df_Skyhub_csv.rename(
                columns={
                    'Longitude RTK': 'Longitude',
                    'Latitude RTK': 'Latitude',
                    'Altitude RTK': 'Altitude'
                },
                inplace=True
            )
        else:
            # Drop old standard columns if they exist to avoid duplicates
            df_Skyhub_csv.drop(columns="Altitude", inplace=True)
            df_Skyhub_csv.rename(
                columns={
                    'Ellipsoidal Height': 'Altitude'
                },
                inplace=True
            )

        # Select only necessary columns that must exist after renaming
        required_cols = ['seconds_since_start', 'Time', 'Longitude', 'Latitude', 'Altitude']
        df_Skyhub_csv = df_Skyhub_csv[[col for col in required_cols if col in df_Skyhub_csv.columns]]

    else:
        if messagebox:
            messagebox.showerror("Error", "Second CSV file not found!")
        else:
            print("Second CSV file not found!")
        return

    # Load the GNSS Output file
    if os.path.exists(input_file_GNSS_out):
        # Check and print corrupt NMEA sentences
        err_gga, err_rmc, err_zda = log_corrupt_nmea_sentences(
            input_file_GNSS_out)
        update_err_values(err_rmc, err_gga, err_zda)
        df_GNSS_out = txt_to_dataframe(input_file_GNSS_out)
        # Drop rows where 'Longitude' is 0.0 or NaN
        df_GNSS_out = df_GNSS_out[(df_GNSS_out['Longitude'] != 0.0) & (
            df_GNSS_out['Longitude'].notna())]
        df_GNSS_out.reset_index(drop=True, inplace=True)
        df_GNSS_out['seconds_since_start'] = df_GNSS_out['timestamp'].apply(
            convert_to_seconds_since_midnight)
        df_GNSS_out['timestamp'] = df_GNSS_out['timestamp'].apply(
            lambda t: pd.Timestamp.combine(pd.Timestamp.today(), t) if isinstance(t, datetime.time) else pd.Timestamp(t))
        df_GNSS_out['Time'] = df_GNSS_out['timestamp'].dt.strftime(
            '%H:%M:%S.%f').str[:-3]  # Keep milliseconds
        df_GNSS_out = df_GNSS_out[['seconds_since_start',
                                   'Time', 'Longitude', 'Latitude', 'Altitude']]
    else:
        if messagebox:
            messagebox.showerror("Error", "txt file not found!")
        else:
            print("txt file not found!")
        return
    if messagebox:
        messagebox.showinfo(
            "Files Loaded", "All files have been loaded successfully!")
    else:
        print("All files have been loaded successfully!")

# Function to execute the EXE with arguments


def run_exe():
    global html_output_file
    exe_path = "dji-log.exe"  # Ensure this is in the same directory or use full path
    api_key = "test_api_key" if DEBUG_MODE else entry_api_key.get()

    if not DEBUG_MODE:
        input_file_DJI_log = entry_file_path_DJI_log.get()
        input_file_Skyhub_csv = entry_file_path_Skyhub_csv.get()
        input_file_GNSS_out = entry_file_GNSS_out.get()

        if not input_file_DJI_log or not input_file_Skyhub_csv or not input_file_GNSS_out:
            messagebox.showerror("Error", "Please select all files!")
            return
    else:
        # **Use test files instead of real ones**
        input_file_DJI_log = r"C:\Users\Teddy\Documents\DJI_Skyhub_logs\output_files\output.csv"
        input_file_Skyhub_csv = r"test_files/vol-cpm4/2025-07-10-13-12-37-position.csv"
        # input_file_DJI_log = r"C:\Users\Teddy\Documents\gitrepos\DJI_Skyhub_logs\output.csv"
        # input_file_Skyhub_csv = r"C:\Users\Teddy\Documents\gitrepos\DJI_Skyhub_logs\test_files\2024-05-03-12-01-02-position.csv"
        input_file_GNSS_out = r"C:\Users\Teddy\Documents\DJI_Skyhub_logs\test_files\vol-cpm4\2022-09-22-10-04-53-gnss-nmea.txt"

    
    # Define your output directory
    output_dir = "output_files"  # or a full path like "./results/output_files"

    # Create the directory if it doesn't exist
    os.makedirs(output_dir, exist_ok=True)

    # Define output file path inside this directory
    output_file = os.path.join(output_dir, "output.csv")
    html_output_file = os.path.join(output_dir, "combined_plots.html")

    # Skip running EXE in debug mode
    if not DEBUG_MODE:
        command_primary = [exe_path, input_file_DJI_log,
                   "--api-key", api_key, "--api-custom-department", "3", "--csv", output_file]

        command_fallback = [exe_path, input_file_DJI_log,
                   "--api-key", api_key, "--csv", output_file]

        try:
            subprocess.run(command_primary, check=True)
        except subprocess.CalledProcessError as e:
            print(f"Primary command failed: {e}. Trying fallback...")
            try:
                subprocess.run(command_fallback, check=True)
            except subprocess.CalledProcessError as e2:
                messagebox.showerror("Error", f"Both commands failed.\nPrimary error: {e}\nFallback error: {e2}")
                return
    else:
        output_file = input_file_DJI_log
        print("DEBUG MODE: Skipping EXE execution")
    # Load test data into DataFrames
    load_dfs(output_file, input_file_Skyhub_csv,
             input_file_GNSS_out, messagebox=messagebox)
    update_error_colors()

# Function to analyze all three dataframes
def analyze_all_dataframes(df_DJI_log, df_Skyhub_csv, df_GNSS_out):
    """
    Analyze all three dataframes for decimal digit patterns.
    
    Parameters:
    df_DJI_log, df_Skyhub_csv, df_GNSS_out: pandas DataFrames
    
    Returns:
    dict: Combined results for all dataframes
    """
    all_results = {}
    
    dataframes = [
        (df_DJI_log, 'df_DJI_log'),
        (df_Skyhub_csv, 'df_Skyhub_csv'), 
        (df_GNSS_out, 'df_GNSS_out')
    ]
    
    for df, name in dataframes:
        all_results[name] = count_decimal_digits(df, name)
    
    return all_results

def calculations():
    global df_DJI_log, df_Skyhub_csv, df_GNSS_out, sheet
    if df_DJI_log is None or df_Skyhub_csv is None or df_GNSS_out is None:
        messagebox.showerror("Error", "Please select all files!")
        return
    if df_DJI_log.empty or df_Skyhub_csv.empty or df_GNSS_out.empty:
        messagebox.showerror("Error", "One or more selected files are empty!")
        return
    # crop the dataframes
    df_DJI_log, df_Skyhub_csv, df_GNSS_out = filter_shared_time(
        df_DJI_log, df_Skyhub_csv, df_GNSS_out)

    # Syncronize data
    time_shift = calculate_gps_lag(df_DJI_log, df_Skyhub_csv)
    update_time_shift(time_shift)

    df_DJI_log = shift_gps_dataframe(
        df_DJI_log, "seconds_since_start", time_shift)

    # Update start time
    update_start_values(
        df_DJI_log['Time'][0], df_Skyhub_csv['Time'][0], df_GNSS_out['Time'][0])

    # Finding undulation
    df_DJI_log['Undulation'] = df_DJI_log['Altitude'] - \
        df_Skyhub_csv['Altitude']

    # Transforming to meters
    # Determine UTM zones for all rows (vectorized)
    df_DJI_log['utm_zone'] = df_DJI_log['Longitude'].apply(get_utm_zone)
    df_Skyhub_csv['utm_zone'] = df_Skyhub_csv['Longitude'].apply(get_utm_zone)
    df_GNSS_out['utm_zone'] = df_GNSS_out['Longitude'].apply(get_utm_zone)

    # Apply function to DataFrame
    df_Skyhub_csv = transform_row(df_Skyhub_csv)
    df_DJI_log = transform_row(df_DJI_log)
    df_GNSS_out = transform_row(df_GNSS_out)

    # Example target_times (dense grid)
    target_times = np.linspace(df_DJI_log['seconds_since_start'].min(
    ), df_DJI_log['seconds_since_start'].max(), num=100000)

    # Get dense interpolated DJI log
    df_DJI_dense = interpolate_dji_log(df_DJI_log, target_times)

    # Create separate KD-Trees for each coordinate
    dji_tree_XY = cKDTree(df_DJI_dense[['easting', 'northing']].values)
    dji_tree_altitude = cKDTree(
        df_DJI_dense[['Altitude']].values-df_DJI_log['Undulation'].median())

   # Compute separate distances and combine them
    skyhub_distances = calculate_separate_distances_combined(
        df_Skyhub_csv, dji_tree_XY, dji_tree_altitude
    )
    df_Skyhub_csv['dist_XY'] = skyhub_distances[:, 0]
    df_Skyhub_csv['dist_alt'] = skyhub_distances[:, 1]

    gnss_distances = calculate_separate_distances_combined(
        df_GNSS_out, dji_tree_XY, dji_tree_altitude)
    df_GNSS_out['dist_XY'] = gnss_distances[:, 0]
    df_GNSS_out['dist_alt'] = gnss_distances[:, 1]

    # Checking validity
    thresholds = {
        60: 2,   # 60th percentile must be ≤ 2 cm
        90: 4,  # 90th percentile ≤ 4 cm
        100: 5  # 100th percentile ≤ 5 cm
    }
    update_percentile_table(sheet,skyhub_distances, gnss_distances, [
                            60, 90, 100], thresholds)
    
    # test for decimal digits
    all_results = analyze_all_dataframes(df_DJI_log, df_Skyhub_csv, df_GNSS_out)
    print(all_results)

# Compute percentiles for each column and convert to cm


def calculate_percentiles(skyhub_distances, gnss_distances, percentiles):
    skyhub_distances_percentiles = np.percentile(
        skyhub_distances[:, 0], percentiles) * 100
    skyhub_altitude_distances_percentiles = np.percentile(
        skyhub_distances[:, 1], percentiles) * 100

    gnss_distances_percentiles = np.percentile(
        gnss_distances[:, 0], percentiles) * 100
    gnss_altitude_distances_percentiles = np.percentile(
        gnss_distances[:, 1], percentiles) * 100

    return {
        "percentiles": percentiles,
        "skyhub_d": skyhub_distances_percentiles,
        "skyhub_alt": skyhub_altitude_distances_percentiles,
        "gnss_d": gnss_distances_percentiles,
        "gnss_alt": gnss_altitude_distances_percentiles,
    }
# Function to update calculated values


def update_percentile_table(sheet, skyhub_distances, gnss_distances, percentiles, thresholds_by_percentile):
    if skyhub_distances is None or gnss_distances is None:
        sheet.set_sheet_data([["No data loaded"]])
        return

    data = calculate_percentiles(skyhub_distances, gnss_distances, percentiles)
    sheet_data = []
    highlight_list = []

    for i, p in enumerate(data["percentiles"]):
        row = [
            f"{p}th",
            f"{data['skyhub_d'][i]:.2f}",
            f"{data['skyhub_alt'][i]:.2f}",
            f"{data['gnss_d'][i]:.2f}",
            f"{data['gnss_alt'][i]:.2f}"
        ]
        sheet_data.append(row)

        threshold = thresholds_by_percentile.get(p, float("inf"))

        # Check each value and set highlight if needed
        for col_index, key in enumerate(["skyhub_d", "skyhub_alt", "gnss_d", "gnss_alt"], start=1):
            value = data[key][i]
            if value > threshold:
                highlight_list.append({
                    "row": i,
                    "column": col_index,
                    "bg": "#FF4C4C",  # red background
                    "fg": "white"
                })
            else:
                highlight_list.append({
                    "row": i,
                    "column": col_index,
                    "bg": "#C8E6C9",  # green background
                    "fg": "black"
                })

    sheet.set_sheet_data(sheet_data, reset_highlights=True)
    for hl in highlight_list:
        sheet.highlight_cells(**hl)

# Function to update calculated values


def update_start_values(var1, var2, var3):
    label_start1.config(text=f"DJI Log: {var1}")
    label_start2.config(text=f"Skyhub Log: {var2}")
    label_start3.config(text=f"GNSS Output: {var3}")

# Function to update parse error values


def update_err_values(var1, var2, var3):
    label_err_rmc.config(text=f"RMC parse errors: {var1}")
    label_err_gga.config(text=f"GGA parse errors: {var2}")
    label_err_zda.config(text=f"ZDA parse errors: {var3}")

# Function to update start time values
def update_time_shift(var1):
    label_timeshift.config(text=f"DJI Lag: {var1}")
    # Calculate equal axis ranges

def get_equal_axis_range(x_data, y_data, padding=0.05):
    x_min, x_max = min(x_data), max(x_data)
    y_min, y_max = min(y_data), max(y_data)
    
    x_range = x_max - x_min
    y_range = y_max - y_min
    max_range = max(x_range, y_range)
    
    x_center = (x_min + x_max) / 2
    y_center = (y_min + y_max) / 2
    
    padded_range = max_range * (1 + padding)
    
    x_range_final = [x_center - padded_range/2, x_center + padded_range/2]
    y_range_final = [y_center - padded_range/2, y_center + padded_range/2]
    
    return x_range_final, y_range_final


def generate_figures():
    threshold_values = np.linspace(0.01, 0.10, 10)  # Define thresholds from 0.01 to 0.10
    alt_threshold_values = np.linspace(0.01, 0.10, 10)  # in meters
    fig1 = go.Figure()

    steps = []
    for i, threshold in enumerate(threshold_values):
        visible = [False] * (4 * len(threshold_values)) + [True]  # 4 traces per threshold, last for DJI

        # Skyhub < threshold
        fig1.add_trace(go.Scatter(
            x=df_Skyhub_csv[df_Skyhub_csv['dist_XY'] < threshold]['northing'],
            y=df_Skyhub_csv[df_Skyhub_csv['dist_XY'] < threshold]['easting'],
            mode='markers',
            name=f'Skyhub (dist_XY < {int(threshold * 100)} cm)',
            visible=(i == 0),
            marker=dict(color='#FF4444', size=4, symbol='circle',
                        line=dict(width=2, color='#CC0000'), opacity=0.8)
        ))

        # Skyhub ≥ threshold
        fig1.add_trace(go.Scatter(
            x=df_Skyhub_csv[df_Skyhub_csv['dist_XY'] >= threshold]['northing'],
            y=df_Skyhub_csv[df_Skyhub_csv['dist_XY'] >= threshold]['easting'],
            mode='markers',
            name=f'Skyhub (dist_XY ≥ {int(threshold * 100)} cm)',
            visible=(i == 0),
            marker=dict(color='#FF9999', size=6, symbol='x',
                        line=dict(width=2, color='#FF4444'), opacity=0.7)
        ))

        # GNSS < threshold
        fig1.add_trace(go.Scatter(
            x=df_GNSS_out[df_GNSS_out['dist_XY'] < threshold]['northing'],
            y=df_GNSS_out[df_GNSS_out['dist_XY'] < threshold]['easting'],
            mode='markers',
            name=f'GNSS (dist_XY < {int(threshold * 100)} cm)',
            visible=(i == 0),
            marker=dict(color='#00AA44', size=4, symbol='circle',
                        line=dict(width=2, color='#006622'), opacity=0.8)
        ))

        # GNSS ≥ threshold
        fig1.add_trace(go.Scatter(
            x=df_GNSS_out[df_GNSS_out['dist_XY'] >= threshold]['northing'],
            y=df_GNSS_out[df_GNSS_out['dist_XY'] >= threshold]['easting'],
            mode='markers',
            name=f'GNSS (dist_XY ≥ {int(threshold * 100)} cm)',
            visible=(i == 0),
            marker=dict(color='#66DD88', size=6, symbol='x',
                        line=dict(width=2, color='#44AA66'), opacity=0.7)
        ))

        # Define slider step
        step = {
        'method': 'update',
        'args': [{'visible': [j // 4 == i for j in range(4 * len(threshold_values))] + [True]},
                 {'title': {'text': f"Easting vs Northing",'x': 0.5}}],
        'label': f"{int(threshold * 100)} cm"  # Display in cm
        }
        steps.append(step)

    # DJI trace (always visible)
    fig1.add_trace(go.Scatter(
        x=df_DJI_log['northing'],
        y=df_DJI_log['easting'],
        mode='lines',
        name='DJI Log',
        line=dict(color='#0066CC', width=1),
        opacity=0.9,
        visible=True
    ))

    # Equal axis range
    all_northing = df_Skyhub_csv['northing'].dropna().tolist() + df_GNSS_out['northing'].dropna().tolist() + df_DJI_log['northing'].dropna().tolist()
    all_easting = df_Skyhub_csv['easting'].dropna().tolist() + df_GNSS_out['easting'].dropna().tolist() + df_DJI_log['easting'].dropna().tolist()

    def get_equal_axis_range(x_data, y_data, padding=0.05):
        x_min, x_max = min(x_data), max(x_data)
        y_min, y_max = min(y_data), max(y_data)
        x_range = x_max - x_min
        y_range = y_max - y_min
        max_range = max(x_range, y_range)
        x_center = (x_min + x_max) / 2
        y_center = (y_min + y_max) / 2
        padded = max_range * (1 + padding)
        return [x_center - padded/2, x_center + padded/2], [y_center - padded/2, y_center + padded/2]

    x_range, y_range = get_equal_axis_range(all_northing, all_easting, padding=0.2)

    fig1.update_layout(
        title="Easting vs Northing",
        xaxis=dict(title="Northing", scaleanchor="y", scaleratio=1, range=x_range, constrain="domain"),
        yaxis=dict(title="Easting", range=y_range, constrain="domain"),
        sliders=[{
            "active": 0,
            "pad": {"b": 10},  # Add space below the slider
            "x": 0.1,          # Optional: shift horizontally
            "y": 1.1,          # Move it above the plot area
            "len": 0.8,        # Width of the slider (0 to 1)
            "currentvalue": {"prefix": "Threshold: "},
            "steps": steps
        }],
        width=1000,
        height=1000,
        autosize=False,
        margin=dict(l=100, r=100, t=150, b=100),  # Increase top margin to make room
        title_x=0.5,
        legend=dict(orientation="v", yanchor="top", y=1, xanchor="left", x=1.02)
    )

    # Fig 2: Northing over time
    fig2 = go.Figure()
    fig2.add_trace(go.Scatter(x=df_DJI_log['seconds_since_start'], y=df_DJI_log['northing'], mode='markers', name='DJI'))
    fig2.add_trace(go.Scatter(x=df_Skyhub_csv['seconds_since_start'], y=df_Skyhub_csv['northing'], mode='markers', name='Skyhub'))
    fig2.add_trace(go.Scatter(x=df_GNSS_out['seconds_since_start'], y=df_GNSS_out['northing'], mode='markers', name='GNSS Output'))
    fig2.update_layout(title="Northing Over Time",title_x=0.5)

    # Fig 3: Easting over time
    fig3 = go.Figure()
    fig3.add_trace(go.Scatter(x=df_DJI_log['seconds_since_start'], y=df_DJI_log['easting'], mode='markers', name='DJI'))
    fig3.add_trace(go.Scatter(x=df_Skyhub_csv['seconds_since_start'], y=df_Skyhub_csv['easting'], mode='markers', name='Skyhub'))
    fig3.add_trace(go.Scatter(x=df_GNSS_out['seconds_since_start'], y=df_GNSS_out['easting'], mode='markers', name='GNSS Output'))
    fig3.update_layout(title="Easting Over Time",title_x=0.5)

    # Fig 4: Altitude with threshold
    fig4 = go.Figure()
    steps4 = []
    for i, threshold in enumerate(alt_threshold_values):
        visible = [False] * (4 * len(alt_threshold_values)) + [True]  # 4 traces per threshold + 1 DJI

        fig4.add_trace(go.Scatter(
            x=df_Skyhub_csv[df_Skyhub_csv['dist_alt'] < threshold]['seconds_since_start'],
            y=df_Skyhub_csv[df_Skyhub_csv['dist_alt'] < threshold]['Altitude'],
            mode='markers', name=f'Skyhub (< {int(threshold*100)} cm)',
            marker_size=4,
            visible=(i == 0), marker=dict(color='red')
        ))
        fig4.add_trace(go.Scatter(
            x=df_Skyhub_csv[df_Skyhub_csv['dist_alt'] >= threshold]['seconds_since_start'],
            y=df_Skyhub_csv[df_Skyhub_csv['dist_alt'] >= threshold]['Altitude'],
            mode='markers', name=f'Skyhub (≥ {int(threshold*100)} cm)',
            marker_size=6,
            visible=(i == 0), marker=dict(color='lightcoral')
        ))
        fig4.add_trace(go.Scatter(
            x=df_GNSS_out[df_GNSS_out['dist_alt'] < threshold]['seconds_since_start'],
            y=df_GNSS_out[df_GNSS_out['dist_alt'] < threshold]['Altitude'],
            mode='markers', name=f'GNSS (< {int(threshold*100)} cm)',
            marker_size=4,
            visible=(i == 0), marker=dict(color='green')
        ))
        fig4.add_trace(go.Scatter(
            x=df_GNSS_out[df_GNSS_out['dist_alt'] >= threshold]['seconds_since_start'],
            y=df_GNSS_out[df_GNSS_out['dist_alt'] >= threshold]['Altitude'],
            mode='markers', name=f'GNSS (≥ {int(threshold*100)} cm)',
            marker_size=6,
            visible=(i == 0), marker=dict(color='lightgreen')
        ))

        step = {
            'method': 'update',
            'args': [
                {'visible': [j // 4 == i for j in range(4 * len(alt_threshold_values))] + [True]},
                {'title': {'text': f"Altitude Over Time", 'x': 0.5}}
            ],
            'label': f"{int(threshold * 100)} cm"
        }
        steps4.append(step)

    # DJI trace (always visible)
    fig4.add_trace(go.Scatter(
        x=df_DJI_log['seconds_since_start'],
        y=df_DJI_log['Altitude'] - df_DJI_log['Undulation'].median(),
        mode='markers', name='DJI - median Undulation',
        marker=dict(color='yellow'),
        marker_size=4,
        visible=True
    ))
    fig4.add_trace(go.Scatter(
        x=df_DJI_log['seconds_since_start'],
        y=df_DJI_log['Altitude'],
        mode='markers', name='DJI',
        marker=dict(color='blue'),
        marker_size=4,
        visible=True
    ))


    fig4.update_layout(
        title={'text': f"Altitude Over Time", 'x': 0.5},
        sliders=[{
            'active': 0,
            'pad': {'t': 50},
            'steps': steps4,
            'currentvalue': {'prefix': 'Threshold: '}
        }],
        xaxis_title="Seconds Since Start",
        yaxis_title="Altitude (m)"
    )

    return [fig1, fig2, fig3, fig4]

def generate_combined_html(figures, auto_open=True):
    global html_output_file
    filename=html_output_file
    divs = []
    for i, fig in enumerate(figures):
        include_js = "cdn" if i == 0 else False  # Include JS only for the first figure
        div = pyo.plot(fig, include_plotlyjs=include_js, output_type='div')
        divs.append(div)

    html_template = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8" />
        <title>Combined Plots</title>
        <style>
            body {{
                font-family: Arial, sans-serif;
                display: flex;
                flex-direction: column;
                align-items: center;
                gap: 40px;
                padding: 40px;
                background-color: #f9f9f9;
            }}
            .plot-container {{
                width: 90%;
                max-width: 1200px;
                box-shadow: 0 4px 12px rgba(0,0,0,0.1);
                background: white;
                padding: 20px;
                border-radius: 12px;
            }}
        </style>
    </head>
    <body>
        {"".join(f'<div class="plot-container">{div}</div>' for div in divs)}
    </body>
    </html>
    """

    with open(filename, "w", encoding="utf-8") as f:
        f.write(html_template)

    print(f"Saved all plots to one HTML file: {filename}")
    if auto_open:
        abs_path = os.path.abspath(filename)
        webbrowser.open(f"file://{abs_path}")
    
def open_offline_graph():
    # Generate figures and save them offline
    figures = generate_figures()
    generate_combined_html(figures)
    

def build_ui(root):
    root.title("DJI Log Processor")
    root.geometry("800x1100")
    root.configure(bg="#f0f0f0")
    root.minsize(600, 700)  # Set minimum window size for responsiveness

    # --- Scrollable canvas setup ---
    outer_frame = ttk.Frame(root)
    outer_frame.pack(fill="both", expand=True)

    canvas = tk.Canvas(outer_frame, bg="#f0f0f0", highlightthickness=0)
    scrollbar = ttk.Scrollbar(outer_frame, orient="vertical", command=canvas.yview)
    scrollable_frame = ttk.Frame(canvas)

    scrollable_frame.bind(
        "<Configure>",
        lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
    )

    window = canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")
    canvas.configure(yscrollcommand=scrollbar.set)

    canvas.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="right", fill="y")

    # Fix canvas resizing with window
    def resize_canvas(event):
        canvas.itemconfig(window, width=event.width)
    canvas.bind("<Configure>", resize_canvas)

    # Enable mousewheel scrolling on all platforms
    def _on_mousewheel(event):
        canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _on_windows_mousewheel(event):  # for Windows + Linux
        canvas.yview_scroll(-1 * int(event.delta / 120), "units")

    def _on_linux_mousewheel_up(event):  # Linux scroll up
        canvas.yview_scroll(-1, "units")
        
    def _on_linux_mousewheel_down(event):  # Linux scroll down
        canvas.yview_scroll(1, "units")

    def _bind_mousewheel(event):
        system = root.tk.call('tk', 'windowingsystem')
        if system == 'aqua':  # macOS
            canvas.bind_all("<MouseWheel>", _on_mousewheel)
        elif system == 'win32':  # Windows
            canvas.bind_all("<MouseWheel>", _on_windows_mousewheel)
        else:  # Linux
            canvas.bind_all("<Button-4>", _on_linux_mousewheel_up)
            canvas.bind_all("<Button-5>", _on_linux_mousewheel_down)
            canvas.bind_all("<MouseWheel>", _on_windows_mousewheel)

    def _unbind_mousewheel(event):
        canvas.unbind_all("<MouseWheel>")
        canvas.unbind_all("<Button-4>")
        canvas.unbind_all("<Button-5>")

    # Bind mousewheel to canvas and root window for better coverage
    canvas.bind("<Enter>", _bind_mousewheel)
    canvas.bind("<Leave>", _unbind_mousewheel)
    root.bind("<MouseWheel>", lambda e: _on_windows_mousewheel(e) if root.tk.call('tk', 'windowingsystem') != 'aqua' else _on_mousewheel(e))
    root.bind("<Button-4>", lambda e: _on_linux_mousewheel_up(e))
    root.bind("<Button-5>", lambda e: _on_linux_mousewheel_down(e))

    # Main container frame (inside scrollable area)
    main_frame = ttk.Frame(scrollable_frame)
    main_frame.pack(fill="both", expand=True, padx=15, pady=15)

    # --- Enhanced Styles ---
    style = ttk.Style()
    style.configure("TButton", padding=6, font=("Segoe UI", 10))
    style.configure("TLabel", font=("Segoe UI", 10))
    style.configure("Title.TLabel", font=("Segoe UI", 14, "bold"), foreground="#2c3e50")
    style.configure("Section.TLabel", font=("Segoe UI", 12, "bold"), foreground="#34495e")
    style.configure("Table.TFrame", background="#f0f0f0")
    
    # Enhanced styles for main buttons
    style.configure("Main.TButton", padding=12, font=("Segoe UI", 12, "bold"))
    style.map("Main.TButton", 
              background=[('active', '#3498db'), ('pressed', '#2980b9')],
              foreground=[('active', 'white'), ('pressed', 'white')])
    
    # Style for Load Files button (primary action)
    style.configure("Primary.TButton", padding=12, font=("Segoe UI", 12, "bold"))
    style.map("Primary.TButton", 
              background=[('active', '#27ae60'), ('pressed', '#229954')],
              foreground=[('active', 'white'), ('pressed', 'white')])

    def add_labeled_entry_horizontal(parent_frame, label, entry_name, browse_command):
        # Create a horizontal frame for each file selection
        row_frame = ttk.Frame(parent_frame)
        row_frame.pack(fill="x", pady=6)
        
        # Label (left side, fixed width)
        ttk.Label(row_frame, text=label, width=22, font=("Segoe UI", 10)).pack(side="left", padx=(0, 8))
        
        # Entry field (expandable middle)
        globals()[entry_name] = ttk.Entry(row_frame, font=("Segoe UI", 9))
        globals()[entry_name].pack(side="left", fill="x", expand=True, padx=(0, 8))
        
        # Browse button (right side)
        ttk.Button(row_frame, text="Browse", command=browse_command, width=10).pack(side="right")

    # --- MAIN TITLE ---
    title_frame = ttk.Frame(main_frame)
    title_frame.pack(fill="x", pady=(0, 20))
    ttk.Label(title_frame, text="DJI Log Processor", font=("Segoe UI", 18, "bold"), 
              foreground="#2c3e50").pack()

    # --- FILE SELECTION SECTION ---
    files_frame = ttk.LabelFrame(main_frame, text="📁 File Selection", padding=15)
    files_frame.pack(fill="x", pady=(0, 15))
    
    add_labeled_entry_horizontal(files_frame, "DJI Log File:", 'entry_file_path_DJI_log', select_file_DJI_log)
    add_labeled_entry_horizontal(files_frame, "Skyhub CSV File:", 'entry_file_path_Skyhub_csv', select_file_Skyhub_csv)
    add_labeled_entry_horizontal(files_frame, "GNSS Output File:", 'entry_file_GNSS_out', select_file_GNSS_out)

    # --- API KEY SECTION ---
    api_frame = ttk.LabelFrame(main_frame, text="🔑 API Configuration", padding=15)
    api_frame.pack(fill="x", pady=(0, 15))
    
    api_row = ttk.Frame(api_frame)
    api_row.pack(fill="x")
    ttk.Label(api_row, text="API Key:", width=22, font=("Segoe UI", 10)).pack(side="left", padx=(0, 8))
    global entry_api_key
    entry_api_key = ttk.Entry(api_row, show="*", font=("Segoe UI", 9))
    entry_api_key.pack(side="left", fill="x", expand=True)

    # --- LOAD FILES BUTTON (Primary Action) ---
    load_button_frame = ttk.Frame(main_frame)
    load_button_frame.pack(pady=15)
    ttk.Button(load_button_frame, text="📂 Load Files", command=run_exe, 
               style="Primary.TButton", width=18).pack()
    
    # Instruction label
    ttk.Label(main_frame, text="↑ Click 'Load Files' first to see parsing errors below ↓", 
              font=("Segoe UI", 9, "italic"), foreground="#7f8c8d").pack(pady=(0, 10))

    # --- PARSING ERRORS SECTION ---
    error_frame = ttk.LabelFrame(main_frame, text="⚠️ GNSS Output Parsing Errors", padding=15)
    error_frame.pack(fill="x", pady=(0, 15))
    
    # Function to update error label colors based on error count
    def update_error_label_color(label, error_text):
        """Update label color based on error count - green if 0, red if >0"""
        try:
            # Extract number from error text (handles formats like "5 errors" or "0 errors")
            import re
            numbers = re.findall(r'\d+', error_text)
            if numbers:
                error_count = int(numbers[0])
                if error_count == 0:
                    # Use style instead of configure for ttk.Label
                    style.configure("GreenError.TLabel", foreground="#27ae60", font=("Segoe UI", 10, "bold"))
                    label.configure(style="GreenError.TLabel")
                else:
                    # Use style instead of configure for ttk.Label
                    style.configure("RedError.TLabel", foreground="#e74c3c", font=("Segoe UI", 10, "bold"))
                    label.configure(style="RedError.TLabel")
            else:
                # Use style for gray color
                style.configure("GrayError.TLabel", foreground="#7f8c8d", font=("Segoe UI", 10, "bold"))
                label.configure(style="GrayError.TLabel")
        except:
            # Use style for gray color as fallback
            style.configure("GrayError.TLabel", foreground="#7f8c8d", font=("Segoe UI", 10, "bold"))
            label.configure(style="GrayError.TLabel")
    
    global label_err_rmc, label_err_gga, label_err_zda, update_error_colors
    
    # Store the update function globally so it can be called from other parts of code
    def update_error_colors():
        """Update all error label colors based on their current text"""
        update_error_label_color(label_err_rmc, label_err_rmc.cget("text"))
        update_error_label_color(label_err_gga, label_err_gga.cget("text"))
        update_error_label_color(label_err_zda, label_err_zda.cget("text"))
    
    # Make the update function globally accessible
    globals()['update_error_colors'] = update_error_colors
    
    # Initialize with default gray style
    style.configure("GrayError.TLabel", foreground="#7f8c8d", font=("Segoe UI", 10, "bold"))
    
    label_err_rmc = ttk.Label(error_frame, text="RMC parse errors: Not loaded yet", 
                              style="GrayError.TLabel")
    label_err_gga = ttk.Label(error_frame, text="GGA parse errors: Not loaded yet", 
                              style="GrayError.TLabel")
    label_err_zda = ttk.Label(error_frame, text="ZDA parse errors: Not loaded yet", 
                              style="GrayError.TLabel")
    
    label_err_rmc.pack(anchor="w", pady=3)
    label_err_gga.pack(anchor="w", pady=3)
    label_err_zda.pack(anchor="w", pady=3)
    
    # Add helper text
    ttk.Label(error_frame, text="🟢 Green = No errors  🔴 Red = Errors found", 
              font=("Segoe UI", 8, "italic"), foreground="#7f8c8d").pack(anchor="w", pady=(10, 0))

    # --- RUN PROCESSOR BUTTON (Secondary Action) ---
    process_button_frame = ttk.Frame(main_frame)
    process_button_frame.pack(pady=15)
    ttk.Button(process_button_frame, text="🚀 Run DJI Log Processor", command=calculations, 
               style="Main.TButton", width=22).pack()

    # --- START TIMES SECTION ---
    time_frame = ttk.LabelFrame(main_frame, text="🕐 Start Times", padding=15)
    time_frame.pack(fill="x", pady=(0, 15))
    
    global label_start1, label_start2, label_start3
    label_start1 = ttk.Label(time_frame, text="DJI Log: Not loaded yet", font=("Segoe UI", 10))
    label_start2 = ttk.Label(time_frame, text="Skyhub Log: Not loaded yet", font=("Segoe UI", 10))
    label_start3 = ttk.Label(time_frame, text="GNSS Output: Not loaded yet", font=("Segoe UI", 10))
    label_start1.pack(anchor="w", pady=2)
    label_start2.pack(anchor="w", pady=2)
    label_start3.pack(anchor="w", pady=2)

    # --- TIME SYNCHRONIZATION SECTION ---
    sync_frame = ttk.LabelFrame(main_frame, text="⏱️ Time Synchronization", padding=15)
    sync_frame.pack(fill="x", pady=(0, 15))
    
    global label_timeshift
    label_timeshift = ttk.Label(sync_frame, text="DJI Lag: Not calculated yet", 
                                font=("Segoe UI", 10, "bold"), foreground="#8e44ad")
    label_timeshift.pack(anchor="w", pady=2)
    ttk.Label(sync_frame, text="The DJI values will be offset by this value to synchronize data", 
              font=("Segoe UI", 9, "italic"), foreground="#7f8c8d").pack(anchor="w", pady=(5, 0))

    # --- RESULTS SECTION ---
    results_title_frame = ttk.Frame(main_frame)
    results_title_frame.pack(fill="x", pady=(20, 10))
    ttk.Label(results_title_frame, text="📊 Distance to DJI Reference", 
              font=("Segoe UI", 14, "bold"), foreground="#2c3e50").pack()

    # --- TABLE FRAME ---
    table_frame = ttk.Frame(main_frame, style="Table.TFrame")
    table_frame.pack(fill="x", pady=(0, 15))

    global sheet
    sheet = tksheet.Sheet(
        table_frame,
        headers = [
        "Percentile",
        "Skyhub XY Dist (cm)",
        "Skyhub Alt Dist (cm)",
        "Output XY Dist (cm)",
        "Output Alt Dist (cm)"
        ],
        show_x_scrollbar=False,
        show_y_scrollbar=False,
        height=120,
        column_width=140,
        show_table_labels=True,
        theme="light green",
    )
    sheet.enable_bindings((
        "single_select",
        "row_select",
        "column_select",
        "column_width_resize",
        "arrowkeys",
        "right_click_popup_menu",
    ))
    sheet.pack(fill="x")
    sheet.hide("row_index")
    sheet.hide("top_left")
    
    # Disable table scrolling while preserving window scrolling
    def disable_table_scroll(event):
        # Allow window scrolling by passing event to canvas
        system = root.tk.call('tk', 'windowingsystem')
        if system == 'aqua':  # macOS
            _on_mousewheel(event)
        elif system == 'win32':  # Windows
            _on_windows_mousewheel(event)
        else:  # Linux
            if event.type == '4':  # Button-4 (scroll up)
                _on_linux_mousewheel_up(event)
            elif event.type == '5':  # Button-5 (scroll down)
                _on_linux_mousewheel_down(event)
            else:
                _on_windows_mousewheel(event)
        return "break"  # Prevent default table scrolling
    
    # Bind scroll events to table and redirect to window scrolling
    sheet.bind("<MouseWheel>", disable_table_scroll)
    sheet.bind("<Button-4>", disable_table_scroll)
    sheet.bind("<Button-5>", disable_table_scroll)

    # --- GRAPHS BUTTON ---
    graph_button_frame = ttk.Frame(main_frame)
    graph_button_frame.pack(pady=15)
    ttk.Button(graph_button_frame, text="📈 Open Graphs", command=open_offline_graph, 
               width=15).pack()
    
# Entry point
if __name__ == "__main__":
    root = tk.Tk()
    build_ui(root)
    root.mainloop()

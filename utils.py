import pynmea2  # For parsing NMEA sentences
import datetime
from scipy.interpolate import interp1d
import numpy as np
from pyproj import Proj, Transformer
import pandas as pd
import os


def parse_gngga_sentence(sentence):
    """
    Parses a GNGGA NMEA sentence using pynmea2 and returns the relevant fields.
    """
    try:
        msg = pynmea2.parse(sentence)

        return {
            'timestamp': msg.timestamp,  # HH:MM:SS
            'Latitude': msg.latitude,  # Decimal degrees
            'Longitude': msg.longitude,  # Decimal degrees
            'fix_quality': msg.gps_qual,  # 0 = No fix, 1 = GPS fix, 2 = DGPS fix
            'num_satellites': msg.num_sats,  # Number of satellites
            'hdop': msg.horizontal_dil,  # Horizontal Dilution of Precision
            'Altitude': msg.altitude,  # Altitude (meters)
        }
    except pynmea2.ParseError:
        return None  # Skip malformed lines


def txt_to_dataframe(gnss_out):
    data = []

    with open(gnss_out, 'r', encoding='utf-8') as file:  # Ensure correct encoding
        for line in file:  # Read line by line
            line = line.strip()  # Remove unwanted whitespace/newlines
            if "GGA" in line:  # Check if it's a GGA sentence
                parsed_data = parse_gngga_sentence(line)
                if parsed_data:
                    data.append(parsed_data)

    return pd.DataFrame(data)

def check_nmea_parse_error(sentence, expected_type):
    try:
        msg = pynmea2.parse(sentence)
        actual_type = msg.sentence_type

        if actual_type != expected_type.upper():
            return False, f"Sentence type mismatch: expected '{expected_type.upper()}', got '{actual_type}'"
        return True, None
    except pynmea2.ParseError as e:
        return False, f"Parse error: {str(e)}"

def log_corrupt_nmea_sentences(file_path):
    corrupt_sentences = []
    error_counts = {"GGA": 0, "RMC": 0, "ZDA": 0}

    with open(file_path, 'r', encoding='utf-8') as file:
        for line_num, line in enumerate(file, start=1):
            line = line.strip()
            if not line.startswith('$'):
                continue

            try:
                sentence_type = line[3:6].upper()
            except IndexError:
                continue  # Skip malformed prefix lines

            if sentence_type in {"GGA", "RMC", "ZDA"}:
                valid, error = check_nmea_parse_error(line, sentence_type)
                if not valid:
                    error_counts[sentence_type] += 1
                    corrupt_sentences.append((line_num, line, error))

    return error_counts["GGA"], error_counts["RMC"], error_counts["ZDA"]


# Define a function to convert lat/lon to UTM
def latlon_to_utm(lat, lon):
    # Determine UTM zone
    utm_zone = int((lon + 180) / 6) + 1

    # Define projections (WGS84 -> UTM)
    proj_utm = Proj(proj="utm", zone=utm_zone, datum="WGS84",
                    ellps="WGS84", south=lat < 0)
    transformer = Transformer.from_proj(
        "epsg:4326", proj_utm, always_xy=True)  # EPSG 4326 = WGS84

    # Convert coordinates
    easting, northing = transformer.transform(lon, lat)

    return easting, northing, utm_zone

# Function to determine UTM zone
def get_utm_zone(lon):
    return (lon + 180) // 6 + 1

def count_decimal_digits(df, df_name, columns=['Longitude', 'Latitude', 'Altitude']):
    """
    Count digits before and after decimal point for specified columns in a dataframe.
    
    Parameters:
    df (pd.DataFrame): Input dataframe
    df_name (str): Name of the dataframe for identification
    columns (list): List of column names to analyze
    
    Returns:
    dict: Dictionary containing results for each column
    """
    results = {}
    
    print(f"\n=== Analysis for {df_name} ===")
    
    for col in columns:
        if col not in df.columns:
            print(f"Column '{col}' not found in {df_name}")
            continue
            
        # Convert to string and handle NaN values
        col_data = df[col].astype(str).replace('nan', '')
        
        # Remove empty strings and NaN representations
        col_data = col_data[col_data != '']
        
        if len(col_data) == 0:
            print(f"No valid data in column '{col}'")
            continue
        
        digits_before = []
        digits_after = []
        
        for value in col_data:
            try:
                # Handle negative numbers
                if value.startswith('-'):
                    value = value[1:]
                
                # Split by decimal point
                if '.' in value:
                    before, after = value.split('.', 1)
                    # Remove leading zeros for before decimal count
                    before = before.lstrip('0') or '0'
                    # Count digits before decimal
                    digits_before.append(len(before))
                    # Count digits after decimal (including trailing zeros)
                    digits_after.append(len(after))
                else:
                    # No decimal point, count all digits as before decimal
                    value_clean = value.lstrip('0') or '0'
                    digits_before.append(len(value_clean))
                    digits_after.append(0)
                    
            except Exception as e:
                print(f"Error processing value '{value}' in column '{col}': {e}")
                continue
        
        if digits_before and digits_after:
            results[col] = {
                'digits_before': {
                    'min': min(digits_before),
                    'max': max(digits_before),
                    'mean': round(np.mean(digits_before), 2),
                    'mode': max(set(digits_before), key=digits_before.count)
                },
                'digits_after': {
                    'min': min(digits_after),
                    'max': max(digits_after),
                    'mean': round(np.mean(digits_after), 2),
                    'mode': max(set(digits_after), key=digits_after.count)
                }
            }
            
            print(f"\nColumn '{col}':")
            print(f"  Digits before decimal: min={results[col]['digits_before']['min']}, "
                  f"max={results[col]['digits_before']['max']}, "
                  f"mean={results[col]['digits_before']['mean']}, "
                  f"mode={results[col]['digits_before']['mode']}")
            print(f"  Digits after decimal:  min={results[col]['digits_after']['min']}, "
                  f"max={results[col]['digits_after']['max']}, "
                  f"mean={results[col]['digits_after']['mean']}, "
                  f"mode={results[col]['digits_after']['mode']}")
    
    return results

# Interpolation function for easting, northing, and altitude
def interpolate_dji_log(df_dji, target_times):
    # Interpolation for easting, northing, altitude using the timestamp or index
    interp_easting = interp1d(
        df_dji['seconds_since_start'], df_dji['easting'], kind='linear', fill_value="extrapolate")
    interp_northing = interp1d(
        df_dji['seconds_since_start'], df_dji['northing'], kind='linear', fill_value="extrapolate")
    interp_altitude = interp1d(
        df_dji['seconds_since_start'], df_dji['Altitude'], kind='linear', fill_value="extrapolate")
    # Apply interpolation to the target times
    easting_dense = interp_easting(target_times)
    northing_dense = interp_northing(target_times)
    altitude_dense = interp_altitude(target_times)

    return pd.DataFrame({
        'seconds_since_start': target_times,
        'easting': easting_dense,
        'northing': northing_dense,
        'Altitude': altitude_dense,
    })


# Function to create transformers and apply transformation to the DataFrame
def transform_row(df):
    # Create transformer for each UTM zone (store transformers in a dict)
    lon_col = "Longitude"
    lat_col = "Latitude"
    zone_col = "utm_zone"
    transformers = {}
    for zone in df[zone_col].unique():
        if zone not in transformers:
            transformers[zone] = Transformer.from_crs(
                "epsg:4326", f"epsg:326{int(zone)}", always_xy=True)

    # Function to apply the transformation row-by-row
    def apply_transform(row):
        # Select the correct transformer based on UTM zone
        transformer = transformers[row[zone_col]]
        easting, northing = transformer.transform(row[lon_col], row[lat_col])
        return pd.Series([easting, northing, row[zone_col]], index=['easting', 'northing', 'utm_zone'])

    # Apply transformation
    df[['easting', 'northing', 'utm_zone']] = df.apply(apply_transform, axis=1)

    return df

# Function to calculate distance from other DataFrames to DJI log
def calculate_separate_distances_combined(df_other, dji_tree_XY, dji_tree_altitude):
    """
    Compute the nearest neighbor distances separately for easting, northing, and altitude,
    and return the result as a single (N, 2) array.
    """
    # Query each KDTree separately
    dist_XY, _ = dji_tree_XY.query(df_other[['easting', 'northing']].values)
    dist_altitude, _ = dji_tree_altitude.query(df_other[['Altitude']].values)

    # Combine distances into a single array with 2 columns
    combined_distances = np.column_stack((dist_XY, dist_altitude))

    return combined_distances  # Shape will be (N, 2)


def calculate_gps_lag(df1, df2, search_range=5):
    """
    Calculate the time lag between two GPS dataframes using direct time shift search.

    Parameters:
    df1, df2 : pandas.DataFrame
        DataFrames containing time and latitude (or another coordinate).
    search_range : int, optional
        The maximum lag to search (default is ±5 seconds).

    Returns:
    float
        Estimated time lag in seconds.
    """
    df_lat = "Latitude"
    time_col = "seconds_since_start"

    # Sort values and reset index
    df1 = df1.sort_values(time_col).reset_index(drop=True)
    df2 = df2.sort_values(time_col).reset_index(drop=True)
    
    print("df2[df_lat] type:", type(df2[df_lat]))
    print("df2[df_lat] columns:", df2[df_lat].columns if hasattr(df2[df_lat], 'columns') else 'Not a DataFrame')
    # Create an interpolation function for df2
    interp_func = interp1d(df2[time_col], df2[df_lat],
                           kind='linear', fill_value="extrapolate")

    # Search for the best shift within a reasonable range
    best_lag = None
    best_correlation = -np.inf
    # Test from -5s to +5s in small steps
    test_lags = np.linspace(-search_range, search_range, num=100)

    for lag in test_lags:
        shifted_time = df1[time_col] + lag
        shifted_lat = interp_func(shifted_time)

        correlation = np.corrcoef(df1[df_lat], shifted_lat)[0, 1]
        if correlation > best_correlation:
            best_correlation = correlation
            best_lag = lag

    return best_lag


def shift_gps_dataframe(df, time_col, time_shift):
    """
    Shifts the time column of df2 by a given time shift.

    Parameters:
    df2 : pandas.DataFrame
        The dataframe to be time-shifted.
    time_col : str
        The name of the time column.
    time_shift : float
        The time shift in seconds (positive or negative).

    Returns:
    pandas.DataFrame
        A new dataframe with the shifted time column.
    """
    df_shifted = df.copy()
    df_shifted[time_col] += time_shift  # Apply the shift
    return df_shifted


def filter_shared_time(df_DJI_log, df_Skyhub_csv, df_GNSS_out):
    """
    This function filters the given DataFrames to keep only the rows where all three 
    have overlapping time ranges based on the 'seconds_since_start' column.

    Parameters:
    - df_DJI_log (DataFrame): The first DataFrame.
    - df_Skyhub_csv (DataFrame): The second DataFrame.
    - df_GNSS_out (DataFrame): The third DataFrame.

    Returns:
    - df_DJI_log_filtered (DataFrame): Filtered version of df_DJI_log.
    - df_Skyhub_csv_filtered (DataFrame): Filtered version of df_Skyhub_csv.
    - df_GNSS_out_filtered (DataFrame): Filtered version of df_GNSS_out.
    """

    # Find the maximum start time (the latest starting time)
    start_time = max(df_DJI_log['seconds_since_start'].min(),
                     df_Skyhub_csv['seconds_since_start'].min(),
                     df_GNSS_out['seconds_since_start'].min())

    # Find the minimum end time (the earliest ending time)
    end_time = min(df_DJI_log['seconds_since_start'].max(),
                   df_Skyhub_csv['seconds_since_start'].max(),
                   df_GNSS_out['seconds_since_start'].max())

    # Filter each DataFrame to keep only rows within the shared time range
    df_DJI_log_filtered = df_DJI_log[(df_DJI_log['seconds_since_start'] >= start_time) & (
        df_DJI_log['seconds_since_start'] <= end_time)]
    df_Skyhub_csv_filtered = df_Skyhub_csv[(df_Skyhub_csv['seconds_since_start'] >= start_time) & (
        df_Skyhub_csv['seconds_since_start'] <= end_time)]
    df_GNSS_out_filtered = df_GNSS_out[(df_GNSS_out['seconds_since_start'] >= start_time) & (
        df_GNSS_out['seconds_since_start'] <= end_time)]

    # Optionally: reset the index after filtering
    df_DJI_log_filtered.reset_index(drop=True, inplace=True)
    df_Skyhub_csv_filtered.reset_index(drop=True, inplace=True)
    df_GNSS_out_filtered.reset_index(drop=True, inplace=True)

    # Return the filtered DataFrames
    return df_DJI_log_filtered, df_Skyhub_csv_filtered, df_GNSS_out_filtered


# Parse HHMMSS.sss format (string) to hours, minutes, seconds, and milliseconds
def convert_to_seconds_since_midnight(timestamp):
    """
    Converts a datetime.time object to seconds since midnight.
    """
    if isinstance(timestamp, str):
        hours = int(timestamp[:2])
        minutes = int(timestamp[3:5])
        seconds = float(timestamp[6:])
    else:  # If timestamp is a datetime.time object
        hours = timestamp.hour
        minutes = timestamp.minute
        seconds = timestamp.second + timestamp.microsecond / 1_000_000

    return hours * 3600 + minutes * 60 + seconds

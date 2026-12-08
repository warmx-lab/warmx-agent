# --- Bundled into the WARM-X skill set for self-containment ---
# Source: WARM-X repository (github.com/MURI-Turbulence/warmx), src/convert_assim_data.py
# Recurring task: convert downloaded reanalysis and run-model files into the
# merge_wind input (grid.<name>, background.<name>), with optional diagnostic
# contour figures (inputs.write_contour) in the repository's shared figure style.
# Upstream author: Thomas S. Lund (GATS / NorthWest Research Associates).
# Utility/workflow script, verbatim from upstream EXCEPT (a) the unused AWE->VTK
# path (source=='awe' branch, writeAWE/writePath methods, pyvista import,
# X/Y_AWE) was removed 2026-06 — nothing in this skill uses the 'awe' source,
# and (b) the geopotential->geometric height conversion added 2026-08
# (issue #263; see GEOPOTENTIAL_SOURCES and Data.toGeometric below), and (c) the
# diagnostic figures take the postprocess stage's shared figure style (issue #678:
# Arimo, TrueType embedding; --typeface cm or --tex the legacy Computer Modern),
# the per-run input_convert.py is read when main() runs (so --help parses with no
# data) and the ambiance package is needed only by the pressure-to-height map.
# WARM-X model source is NOT included; private — do not redistribute.

# System and data tools
import argparse
import os
import sys
import types
import copy
import math
import time
import glob
import array
import numpy as np
import xarray as xr
#from dask.distributed import Client
# Force off-screen plt
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
# Atmospheric package to translate pressure level to height (needed by the
# pressure-level sources alone; the figure style and --help do not need it)
try:
    from ambiance import Atmosphere
except ImportError:  # pragma: no cover - depends on the interpreter
    class Atmosphere:
        """Stands in for ambiance.Atmosphere where the package is absent."""
        @staticmethod
        def from_pressure(*_a, **_k):
            raise ImportError("convert_assim_data: the pressure-to-height map needs the "
                              "ambiance package (the assimilation interpreter, "
                              "skill/warmx/reference/site-vega.md)")
# The shared figure style (issue #678), imported as the grid stage's plot_grid.py does.
_PP = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "..", "..", "postprocess", "scripts"))
if _PP not in sys.path:
    sys.path.insert(0, _PP)
import plot_style as S
import traceback
import warnings
# Height-datum conversion shared with build_background.py (issue #263).
# The module sits next to this script, which is how it is always invoked
# (python <skill>/stages/assimilation/scripts/convert_assim_data.py), so the
# script directory is already on sys.path ahead of the working directory.
if os.path.dirname(os.path.abspath(__file__)) not in sys.path:   # python -I
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from runmodel_common import geopotential_to_geometric

# Input variables: the per-run input_convert.py of the working directory, read by
# load_inputs() when main() runs; until then a placeholder (or a module a caller has
# registered as input_convert) with the subset bounds defaulted to None.
_SUBSET_KEYS = ('t0', 't1', 'lat0', 'lat1', 'lon0', 'lon1', 'z0', 'z1')


def _with_defaults(mod):
    for k in _SUBSET_KEYS:
        if not hasattr(mod, k):
            setattr(mod, k, None)
    return mod


inputs = _with_defaults(sys.modules.get('input_convert')
                        or types.ModuleType('input_convert'))


def load_inputs():
    """Import input_convert.py from the working directory as the module's `inputs`."""
    global inputs
    current_directory = os.getcwd()
    if current_directory not in sys.path:
        sys.path.insert(0, current_directory)
    import input_convert
    inputs = _with_defaults(input_convert)
    return inputs

# COORDINATES
TIME_STRS   = ["time","valid_time"]
LAT_STRS    = ["lat","latitude","y"]
LON_STRS    = ["lon","longitude","x"]
# If the geopotential height does not vary in space(H_VARY_STRS),
# pressure native heights(H_STRS) will be translated to meters via ambiance package.
H_STRS      = ["ht","level","lev","isobaricinhpa","pressure_level","height"]
H_VARY_STRS = ["h","z","gh"]
# VARIABLES
# Note these will not be used if variables are set in inputs
U_STRS      = ["u"]
V_STRS      = ["v"]
T_STRS      = ["t","nt"]
P_STRS      = ["p"]

# HEIGHT DATUM (issue #263)
# The merge lattice, the solver grid and every run-model source are GEOMETRIC
# altitude; the reanalysis sources report GEOPOTENTIAL height, which is
# smaller by the curvature term z*z/(reff + z) plus the 9.80665/g0(lat)
# renormalization: +308 m at 40 km, +1.74 km at 100 km (lat -30.25). The
# two unit strings below name the datum outright and are converted wherever
# they appear. Units of plain 'm' carry NO datum, so those sources are
# resolved from the SOURCE token instead:
#   era     ERA5 'z' [m**2 s**-2] -- geopotential/g0 = geopotential metres
#   merra   MERRA-2 'H' [m]       -- mid-layer geopotential height
#   jawara  JAWARA 'z' [m]        -- geopotential height (jawara_download.py)
#   gfs     GFS 'gh' [gpm]
# jawara_t is deliberately ABSENT: build_background.py already delivers it on
# CONDOR's geometric heights (it converts JAWARA's z before the regrid), so
# the token is a geometric source here. navgem, condor, hwm and msis report
# geometric height and are likewise absent.
GEOPOTENTIAL_SOURCES = {"era", "merra", "jawara", "gfs"}
GEOPOTENTIAL_UNITS   = ["m**2s**-2", "gpm"]

# Output underlying data grid
# Crucial if the output grid is multi-dimensional
write_grid = True

def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Convert downloaded reanalysis / run-model files into the "
                    "merge_wind input, as configured by input_convert.py in the "
                    "working directory.")
    S.add_typeface_args(ap)     # --tex / --no-tex / --typeface {arimo,cm}
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    use_tex, typeface = S.resolve_typeface(args)
    S.setup_style(use_tex, typeface)
    load_inputs()

    # Allow blank PATH
    if len(inputs.NAME) == 1:
        inputs.NAME=[inputs.NAME[0]]*len(inputs.FILE_NAME)
    if len(inputs.SOURCE) == 1:
        inputs.SOURCE=[inputs.SOURCE[0]]*len(inputs.FILE_NAME)
    if not hasattr(inputs,'PATH') or len(inputs.PATH) == 0:
        inputs.PATH=['']*len(inputs.FILE_NAME)
    if len(inputs.PATH) == 1:
        inputs.PATH=[inputs.PATH[0]]*len(inputs.FILE_NAME)
    if not (len(inputs.NAME) == len(inputs.SOURCE) == len(inputs.FILE_NAME) == len(inputs.PATH)):
        raise KeyError("ERROR: File Source List Incomplete")

    # Loop over input list. Loop is broken after one cycle if combining list is requested (inputs.combine).
    for name, source, file_name, path in zip(inputs.NAME, inputs.SOURCE, inputs.FILE_NAME, inputs.PATH):

        # Initialize file object
        # Pass full input list if combining data into single object
        last_timer = time.perf_counter()
        if hasattr(inputs, 'combine') and inputs.combine:
            file_obj = FileObj(name=inputs.NAME,source=inputs.SOURCE,file_name=inputs.FILE_NAME,path=inputs.PATH)
        else:
            file_obj = FileObj(name=name,source=source,file_name=file_name,path=path)
        print(file_obj)

        # Read data
        d1 = file_obj.readData()
        last_timer = timer(last_timer,'Read')
        #print(d1)

        # Define subset
        sub = Subset(inputs.t0,inputs.t1,inputs.lat0,inputs.lat1,inputs.lon0,inputs.lon1,inputs.z0,inputs.z1)

        # Interpolate data to subset
        interp = False
        if hasattr(inputs, 'interp_method'):
            method = inputs.interp_method
            if method == 'linear' or method == 'cubic':
                interp = True
                sub.setGrid(inputs.dt,inputs.dlat,inputs.dlon,inputs.dz)
                # issue #263: the interpolated dataset is derived, so it
                # carries no source token -- hand it the parent's datum.
                d2 = Data( d1.interpLatLon(sub, method),
                           geopotential=d1.geopotential )
                last_timer = timer(last_timer,'Interp')

        # Write z profile
        if hasattr(inputs, 'write_prof') and inputs.write_prof:
            d1.outputProf(inputs.t_prof,inputs.lat_prof,inputs.lon_prof,file_obj.name[0])
            last_timer = timer(last_timer,'Prof')
            if interp:
                d2.outputProf(inputs.t_prof-inputs.t0,inputs.lat_prof,inputs.lon_prof,file_obj.name[0]+'interp')
                last_timer = timer(last_timer,'Prof Interp')

        # Find min Richardson Number profile
        if hasattr(inputs, 'write_min_stability') and inputs.write_min_stability:
            d1.getStability(sub)
            last_timer = timer(last_timer,'Stab')

        # Contour on sub1
        if hasattr(inputs, 'write_contour') and inputs.write_contour:
            if hasattr(inputs, 'z_contour_mean_top'):
                z_contour_mean_top = inputs.z_contour_mean_top
            else:
                z_contour_mean_top = None
            sub1 = Subset(inputs.t0,inputs.t1,inputs.lat0,inputs.lat1,inputs.lon0,inputs.lon1,inputs.z_contour,z_contour_mean_top)
            d1.contour(sub1,file_obj.name[0])
            last_timer = timer(last_timer,'Contour')
            if interp:
                sub2 = Subset(None,None,None,None,None,None,inputs.z_contour,z_contour_mean_top)
                d2.contour(sub2,file_obj.name[0]+'interp')
                last_timer = timer(last_timer,'Contour Interp')

        # Write data
        if hasattr(inputs, 'write_data') and inputs.write_data:
            if interp:
                sub_all = Subset(None,None,None,None,None,None,None,None)
                d2.writeData(sub_all,file_obj.name[0],write_grid)
            else:
                d1.writeData(sub,file_obj.name[0],write_grid)
            last_timer = timer(last_timer,'Write')

        # Quit loop if list was combined
        if hasattr(inputs, 'combine') and inputs.combine:
            break


class FileObj:
    def __init__(self, name, source, file_name, path=''):
        self.name = []
        self.source = []
        self.file_name = []
        self.path = []
        if not isinstance(name, list):
            name = [name]
            path = [path]
            file_name = [file_name]
            source = [source]
        for index, nam in enumerate(name):
            self.name.append(name[index])
            self.source.append(source[index].lower())
            self.file_name.append(file_name[index])
            if len(path[index]) == 0:
                path[index] = '.'
            if path[index][-1] != '/':
                path[index] += '/'
            self.path.append(path[index])
    def __str__(self):
        if self.source[0] == 'jawara':
            return f"\nName: {self.name}\nSource: {self.source}\nFiles: {self.path}?{self.file_name}"
        else:
            return f"\nName: {self.name}\nSource: {self.source}\nFile: {self.path}{self.file_name}"
    def isGeopotential(self):
        # True when this file set's heights are geopotential (issue #263).
        # A combined list (combine=True) is merged into ONE dataset sharing
        # ONE vertical coordinate, so its sources are same-datum by
        # construction -- the field-union pairs (hwm+msis, condor+msis,
        # condor+jawara_t) are all geometric. Any geopotential member
        # therefore names the datum of the merged height field.
        return any(s in GEOPOTENTIAL_SOURCES for s in self.source)
    def readData(self):
        # Create a list of all files to open
        files = []
        for name, source, file_name, path in zip(self.name, self.source, self.file_name, self.path):
            file = os.path.join(path, file_name)
            if os.path.isfile(file) or any(glob.iglob(file)):
                files.append(file)
            elif any(glob.iglob(file+'*')):
                f_list = glob.glob(file+'*')
                for file in f_list:
                    files.append(file)
            elif any(glob.iglob(path+'*'+file_name)):
                f_list = glob.glob(path+'*'+file_name)
                for file in f_list:
                    files.append(file)
        #print("FILES",files)
        if source == 'gfs':
            # Read all time instances of gfs data in parallel
            # Preprocess will join time instances/time step and only return data variables
            # GFS stores data on two different types of level
            key_hpa= 'isobaricInhPa'
            ds_hpa = xr.open_mfdataset(
                     files, 
                     combine="by_coords",
                     parallel=True,
                     decode_timedelta=True,
                     backend_kwargs={'filter_by_keys': {'typeOfLevel': key_hpa}},
                     preprocess=preprocess_gfs,
            )
            key_pa = 'isobaricInPa'
            ds_pa  = xr.open_mfdataset(
                     files, 
                     combine="by_coords",
                     parallel=True,
                     decode_timedelta=True,
                     backend_kwargs={'filter_by_keys': {'typeOfLevel': key_pa}},
                     preprocess=preprocess_gfs,
            )

            print('\033[93m'+'These warnings list the variables that are sampled on a different grid\n'+'\033[0m')

            # Join Pa to hPa levels
            print('Merging gfs isobaric levels...')
            ds_pa[key_pa] = ds_pa[key_pa]/100
            ds_mod = ds_pa.rename({key_pa:key_hpa})
            merged_ds = xr.merge([ds_mod,ds_hpa])
            print(merged_ds)

            data = Data(merged_ds,geopotential=self.isGeopotential())
#        elif source == 'jawara':
#            # JAWARA data is stored in files ending in 
#            if hasattr(inputs,'VARIABLES'):
#                file_fields = ["Z"]
#                for var in inputs.VARIABLES:
#                    file_fields.append(var.upper())
#            else:
#                file_fields = ["Z", "U", "V", "T"]
#            for field in file_fields:
#                files = path + field + file_name
#                print(files)
#                if not os.path.exists(files):
#                    print(f"ERROR: The file {files} does not exist!")
#                    raise NameError
#                ds = xr.open_dataset(files,decode_timedelta=True)
#                df = ds[field.lower()]
#                # Append each data field to dataset
#                try:
#                    dr = xr.merge([dr, df])
#                except:
#                    dr = ds
#                ds.close()
#            data = Data(dr)
        #elif files[0][-2:] == 'h5':
        elif source == 'navgem':
            h_name = 'Geometric_height_levels'
            lat_name = 'Latitudes_1d'
            lon_name = 'Longitudes_1d'
            time_name = 'Actual_date-time'
            for file in files:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    dr = xr.open_dataset(file,decode_timedelta=True,group='/Geometry',engine="h5netcdf")
                    da = xr.open_dataset(file,decode_timedelta=True,group='/Meteorology',engine="h5netcdf")
                dr = xr.merge([dr,da])
                da.close()
                dr = dr.assign_coords(
                    phony_dim_0=dr[h_name],
                    phony_dim_1=dr[lat_name],
                    phony_dim_2=dr[lon_name],
                    ).swap_dims({
                    "phony_dim_0": h_name,
                    "phony_dim_1": lat_name,
                    "phony_dim_2": lon_name,
                })
                dr = dr.where(dr != -99999)

                dt = xr.open_dataset(file,decode_timedelta=True,group='/Timing',engine="h5netcdf")
                time_bytes = dt[time_name].values
                dt.close()
                time_str = str(time_bytes, 'utf-8')
                #print(time_str,type(time_str))
                date = np.datetime64('%s-%s-%sT%s' % (time_str[0:4], time_str[4:6], time_str[6:8], time_str[8:10]))
                #print(date)
                dr = dr.assign_coords(time=np.array([date]))

                dr = dr.rename({h_name:'ht', lat_name:'latitude', lon_name:'longitude', 'zonal_wind':'u', 'meridional_wind':'v', 'air_temperature':'t', 'pressure':'p'})

                # Append each data field to dataset
                try:
                    #ds = xr.merge([ds, dr])
                    ds = xr.concat([ds, dr], dim='time')
                except:
                    ds = dr
                dr.close()
            data = Data(ds,geopotential=self.isGeopotential())
        else:
#            client = Client()
#            ds = xr.open_mfdataset(
#                 files, 
#                 combine="by_coords",
#                 parallel=True,
#                 decode_timedelta=True,
#                 #backend_kwargs={'filter_by_keys': {'typeOfLevel': key_pa}},
#                 #preprocess=,
#            )
            for file in files:
                dr = xr.open_dataset(file,decode_timedelta=True)
                # Append each data field to dataset
                try:
                    ds = xr.merge([ds, dr])
                except:
                    ds = dr
                dr.close()
            data = Data(ds,geopotential=self.isGeopotential())

        return data

def preprocess_gfs(ds):
    # Define the list of variables to reduce the size of data
    if hasattr(inputs,'VARIABLES'):
        file_fields = []
        for var in inputs.VARIABLES:
            file_fields.append(var.lower())
        if 'gh' not in file_fields:
            file_fields.append('gh')
    else:
        file_fields = ['u','v','t','gh']
    # Preprocess GFS data and expand timestep to real time needed to join
    dx = ds.expand_dims(['time'])
    if dx['step'].values > 0:
        #print('STEP', dx['time'].values[0], dx['step'].values,' \n\n\n')
        dx['time'].values[0] = addTime( dx['time'].values[0], dx['step'].values )
        dx['step'].values = 0
    return dx[file_fields]

class Data:
    def __init__(self, ds, geopotential=None):
        self.ds = ds
        self.time_scale = 1
        self.lat_scale  = 1
        self.lon_scale  = 1
        self.h_scale    = 1
        self.reverselat = False
        self.reversehs  = False
        self.h_vary     = False
        self.h_translate= False
        # Height datum of this dataset (issue #263). None resolves it from
        # the height units alone; the caller passes the SOURCE verdict
        # (FileObj.isGeopotential) for the sources whose units are a bare
        # 'm' and so carry no datum. getFields() then promotes it to True
        # for the units that name geopotential outright. A dataset re-wrapped
        # from a derived one must be handed the parent's flag -- a derived
        # dataset carries no source token.
        self.geopotential = bool(geopotential)
        self.getFields()
    def __str__(self):
        if self.h_name is None:
            return f"{self.n_lons} {self.n_lats} {self.n_hs} {len(self.fields)} {self.n_times}\nFields {self.fields}\nTimes = {self.ds[self.time_name].values}\n{self.ds}\n"
        else:
            return f"{self.n_lons} {self.n_lats} {self.n_hs} {len(self.fields)} {self.n_times} {self.h_vary} {self.reversehs}\nLons ({self.lon_units}) = {self.ds[self.lon_name].values}\nLats ({self.lat_units}) = {self.ds[self.lat_name].values}\nhs ({self.h_units}) = {self.ds[self.h_name].values}\nFields {self.fields}\nTimes ({self.time_units}) = {self.ds[self.time_name].values}\n{self.ds}\n"

    def getFields(self):
        self.lowercaseNames()

        self.time_name = self.getName( TIME_STRS, True  )
        self.lat_name  = self.getName( LAT_STRS,  True  )
        self.lon_name  = self.getName( LON_STRS,  True  )
        self.h_name    = self.getName( H_STRS,    False  )

        # Get variables either listed in inputs or search
        self.fields = []
        if hasattr(inputs,'VARIABLES'):
            for var in inputs.VARIABLES:
                var_name = self.getName( var, True )
                self.fields.append(var_name)
        else:
            self.u_name    = self.getName( U_STRS,    False )
            self.v_name    = self.getName( V_STRS,    False )
            self.t_name    = self.getName( T_STRS,    False )
            self.p_name    = self.getName( P_STRS,    False )
            if self.u_name is not None:
                self.fields.append(self.u_name)
            if self.v_name is not None:
                self.fields.append(self.v_name)
            if self.t_name is not None:
                self.fields.append(self.t_name)
            if self.p_name is not None:
                self.fields.append(self.p_name)
#        self.ds = self.ds[self.fields]

        # Get size of grid
        self.n_times = self.ds[self.time_name].values.size
        self.n_lats  = self.ds[self.lat_name ].values.size
        self.n_lons  = self.ds[self.lon_name ].values.size
        # Return AWE data with no heights
        if self.h_name is None:
            self.n_hs = 0
            return
        else:
            self.n_hs= self.ds[self.h_name   ].values.size
#        print(self.n_times,self.n_lats,self.n_lons,self.n_hs)

        # Get coord units
        try:
            self.time_units = getUnits(self.ds[self.time_name])
        except:
            self.time_units = None
            if not isinstance(self.ds[self.time_name].values, np.datetime64):
                print("Could not obtain time units", attrs)

        # Set scaling factors from units
        # Convention is data/scale = subset units
        if self.time_units is not None:
            if 'min' in self.time_units:
                self.time_scale = 60
            elif 'sec' in self.time_units:
                self.time_scale = 3600
        self.lat_units  = getUnits(self.ds[self.lat_name ])
        self.lon_units  = getUnits(self.ds[self.lon_name ])
        self.h_units    = getUnits(self.ds[self.h_name   ])
        if self.h_units is not None:
            if 'km' in self.h_units:
                self.h_scale = 1/1000
            # A plain height COORDINATE whose units name the geopotential
            # datum outright takes the same unit scaling and promotion as
            # the h_vary branch below -- no shipped source stages its
            # heights this way, but the module contract ("converted
            # wherever they appear") must hold on both branches (issue
            # #263 review).
            if self.h_units.replace(" ","") == 'm**2s**-2':
                self.h_scale = 9.80665
            if self.h_units.replace(" ","") in GEOPOTENTIAL_UNITS:
                self.geopotential = True
        self.h_vary_name = self.getName( H_VARY_STRS, False )
        if self.h_vary_name is not None:
            self.h_vary = True
            self.h_vary_units = getUnits(self.ds[self.h_vary_name]).replace(" ","")
            if self.h_vary_units == 'm**2s**-2':
                # WMO geopotential metre: geopotential/9.80665. The divisor is
                # the DEFINITION of the unit, not a gravity model, so it is
                # applied before the datum conversion below (issue #263).
                self.h_scale = 9.80665
            elif not(self.h_vary_units == 'm' or self.h_vary_units == 'gpm'):
                print("Could not obtain height units!", self.h_vary_units)
                self.h_vary = False
            if self.h_vary_units in GEOPOTENTIAL_UNITS:
                self.geopotential = True
            #print(self.ds[self.h_vary_name].attrs,self.h_scale)
        else:
            # Vertical grid can be in terms of pressure levels
            keys = ["pa","pressure"]
            for key in keys:
                if key in self.h_name.lower():
                    self.h_translate = True
                    break
            if self.h_translate:
                if self.h_units is None:
                    raise TypeError("Height Units required for Pressure!")
                # self, not a local: getHeight divides the level values by
                # self.h_scale to reach the Pa that Atmosphere.from_pressure
                # expects, so a local assignment left the pressure
                # unconverted. hPa -> 1/100 reproduces the *100 that bwkZ
                # applies to the same values.
                if 'kpa' in self.h_units:
                    self.h_scale = 1/1000
                elif 'hpa' in self.h_units:
                    self.h_scale = 1/100
        # Check for backwards ordering
        if self.ds[self.lat_name ].values[0] > self.ds[self.lat_name ].values[-1]:
            self.reverselat = True
        if self.bwkZ():
            self.reversehs  = True

    def lowercaseNames(self):
        # Build rename mappings for data variables
        var_renames = {
            name: name.lower()
            for name in self.ds.data_vars
            if name.lower() != name  # only rename if actually changes
        }

        # Build rename mappings for coordinates
        coord_renames = {
            name: name.lower()
            for name in self.ds.coords
            if name.lower() != name  # avoid redundant rename
        }

        # Combine rename mappings, checking for collisions
        all_renames = {**coord_renames, **var_renames}

        # Detect duplicate lowercase names (e.g. "Temp" and "temp")
        lower_names = [v for v in all_renames.values()]
        duplicates = {x for x in lower_names if lower_names.count(x) > 1}
        if duplicates:
            raise ValueError(f"Cannot lowercase safely — duplicates detected: {duplicates}")

        # Rename dimensions as well
        dim_renames = {
            dim: dim.lower()
            for dim in self.ds.dims
            if dim.lower() != dim
        }

        # Apply all renames
        self.ds = self.ds.rename({**all_renames, **dim_renames})
        return

    def getName(self, strs, mando):
        if isinstance(strs, list):
            ltry = strs
        else:
            ltry = [strs]
        for field in ltry:
            field = field.lower()
            try:
                vals = self.ds[field].values
                return field
            except:
                continue
        if mando:
            raise TypeError("Field NOT Found!",strs)
        return None

    def bwkZ(self):
        h0 = self.ds[self.h_name].values[0]
        h1 = self.ds[self.h_name].values[-1]
        if self.h_vary:
            l_times=[0]
            l_lats =[0]
            l_lons =[0]
            values = [np.array(l_times),np.array(l_lats),np.array(l_lons)]
            keys = [self.time_name,self.lat_name,self.lon_name]
            range_dict = {}
            for i in range(len(keys)):
                range_dict[keys[i]] = values[i]
            H = self.ds.isel(range_dict)[self.h_vary_name].squeeze()
            for hh in H.values:
                if math.isnan(hh) == False:
                    z0 = hh
                    break
            for hh in reversed(H.values):
                if math.isnan(hh) == False:
                    z1 = hh
                    break
        elif self.h_translate:
            z0 = Atmosphere.from_pressure(h0*100).h[0]
            z1 = Atmosphere.from_pressure(h1*100).h[0]
        else:
            z0 = h0
            z1 = h1
        return (z0 > z1)

    def toGeometric(self, h, lat=None, lat_axis=None):
        # Geometric altitude [m] from height h on THIS dataset's datum
        # (issue #263). A geometric source returns h unmodified -- the same
        # object, so a geometric product is bit-unchanged. A geopotential
        # source is mapped by z = R*h/(R - h) with R the NRLMSIS GLATF
        # effective radius; non-finite entries propagate untouched.
        #   lat       latitude [deg] the radius is evaluated at; default is
        #             the mean of this dataset's latitude axis (a single
        #             representative column -- R varies by 0.7% pole to
        #             equator, i.e. 1.7 m of the 40 km displacement)
        #   lat_axis  index of the latitude axis of h, for a multi-
        #             dimensional h whose R varies along it; lat is reshaped
        #             onto that axis and broadcast over the others
        if not self.geopotential:
            return h
        if lat is None:
            lat = np.mean(self.ds[self.lat_name].values)
        lat = np.asarray(lat, dtype='f8')
        if lat_axis is not None:
            lat = np.reshape(lat, [-1 if i == lat_axis else 1
                                   for i in range(np.ndim(h))])
        return geopotential_to_geometric(h, lat)

    def getHeight(self,time_in,lat_in,lon_in):
        z = []
        #print(self.h_vary,self.h_vary_name)
        if self.h_vary:
            if time_in is None:
                l_times=[0]
                l_lats =[0]
                l_lons =[0]
            else:
                l_times=[time_in]
                if lat_in is None:
                    l_lats = [np.min(self.ds[self.lat_name].values.squeeze())]
                else:
                    l_lats =[lat_in ]
                if lon_in is None:
                    l_lons = [np.min(self.ds[self.lon_name].values.squeeze())]
                else:
                    l_lons =[lon_in ]
            values = [np.array(l_times),np.array(l_lats),np.array(l_lons)]
            keys = [self.time_name,self.lat_name,self.lon_name]
            range_dict = {}
            for i in range(len(keys)):
                range_dict[keys[i]] = values[i]
            if time_in is not None:
                ds_sub = self.ds.sel(range_dict, method='nearest')
            else:
                ds_sub = self.ds.isel(range_dict)
            z = ds_sub[self.h_vary_name].values.squeeze()/self.h_scale
            # issue #263: on the selected column's own latitude
            z = self.toGeometric(z,lat=ds_sub[self.lat_name].values)
        elif self.h_translate:
            # Atmosphere.from_pressure returns GEOMETRIC altitude already --
            # never datum-converted (issue #263), including for a source
            # whose token says geopotential but whose file carries no
            # height field (e.g. an ERA5 download without 'z').
            for p in self.ds[self.h_name].values:
                z.append(Atmosphere.from_pressure(p/self.h_scale).h[0])
        else:
            z = self.ds[self.h_name].values/self.h_scale
            # Geometric for every source that reaches here today; the call
            # is a no-op unless a geopotential source appears with its
            # heights on the plain coordinate (issue #263).
            z = self.toGeometric(z)
        return z

    def getRange(self,sub):
        # These are translated to data ranges to compare values
        sub_t = self.translateRange(sub)

        # Get index range from header values
        i_times = extractSub(self.ds[self.time_name].values,sub_t.times)
        i_lats  = extractSub(self.ds[self.lat_name ].values,sub_t.lats)
        i_lons  = extractSub(self.ds[self.lon_name ].values,sub_t.lons)
        i_hs    = extractSub(self.ds[self.h_name   ].values,sub_t.hs)

        if SEL:
            time0 = self.ds[self.time_name].values[i_times[0]]
            time1 = self.ds[self.time_name].values[i_times[1]]
            lat0 = self.ds[self.lat_name].values[i_lats[0]]
            lat1 = self.ds[self.lat_name].values[i_lats[1]]
            lon0 = self.ds[self.lon_name].values[i_lons[0]]
            lon1 = self.ds[self.lon_name].values[i_lons[1]]
            h0 = self.ds[self.h_name].values[i_hs[0]]
            h1 = self.ds[self.h_name].values[i_hs[1]]
            values = [slice(time0,time1),slice(lat0,lat1),slice(lon0,lon1),slice(h0,h1)]
        else:
            # Set dictionary values. Note that lists are required for dict
            l_times = []
            isk = 1
            if i_times[0] > i_times[1]:
                isk =-1
            i0 = i_times[0]  
            i1 = i_times[1]+isk
            for time in range(i0,i1,isk):
                l_times.append(time)
    
            l_lats = []
            isk = 1
            if i_lats[0] > i_lats[1]:
                isk =-1
            i0 = i_lats[0]  
            i1 = i_lats[1]+isk
            for time in range(i0,i1,isk):
                l_lats.append(time)
            if self.reverselat:
                l_lats.reverse()
    
            l_lons = []
            if i_lons[0] == i_lons[1]:
                l_lons.append(i_lons[0])
            elif i_lons[0] > i_lons[1]:
                for n in range(i_lons[0],self.n_lons):
                    l_lons.append(n)
                for n in range(0,i_lons[1]+1):
                    l_lons.append(n)
            else:
                for n in range(i_lons[0],i_lons[1]+1):
                    l_lons.append(n)
    
            l_hs = []
            isk = 1
            if i_hs[0] > i_hs[1]:
                isk =-1
            i0 = i_hs[0]  
            i1 = i_hs[1]+isk
            for time in range(i0,i1,isk):
                l_hs.append(time)
            if self.reversehs:
                l_hs.reverse()
    
            #print(i_times,i_lats,i_lons,i_hs)
            #print(l_times,l_lats,l_lons,l_hs)
            values = [np.array(l_times),np.array(l_lats),np.array(l_lons),np.array(l_hs)]

        keys = [self.time_name,self.lat_name,self.lon_name,self.h_name]
        range_dict = {}
        for i in range(len(keys)):
            range_dict[keys[i]] = values[i]
        return range_dict

    def translateRange(self,sub_in):
        sub = copy.deepcopy(sub_in)

        if self.ds[self.time_name].size == 1:
            sub.times[0] = self.ds[self.time_name]
        else:
            t0 = self.ds[self.time_name].values[0]
            for i, time in enumerate(sub.times):
                if sub.times[i] is not None:
                    sub.times[i] = addTime(t0, time)
                    if self.time_scale != 1:
                        sub.times[i] = sub.times[1]*self.time_scale
            for i, time in enumerate(sub.l_times):
                sub.l_times[i] = addTime(t0, time)
                if self.time_scale != 1:
                    sub.l_times[i] = sub.l_times[1]*self.time_scale

        if self.ds[self.lon_name ].values[-1] > 180:
            for i, lon in enumerate(sub.lons):
                if lon is not None and lon < 0:
                    sub.lons[i] += 360
            for i, lon in enumerate(sub.l_lons):
                if lon is not None and lon < 0:
                    sub.l_lons[i] += 360

        z = self.getHeight(sub.times[0],sub.lats[0],sub.lons[0])
        for i, hh in enumerate(sub.hs):
            if hh is not None:
                indx = findNearestIndex(z,hh)
                sub.hs[i] = self.ds[self.h_name].values[indx]
        for i, hh in enumerate(sub.l_hs):
            indx = findNearestIndex(z,hh)
            sub.l_hs[i] = self.ds[self.h_name].values[indx]

        return sub

    def interpLatLon( self, sub, order ):
        # Get translated range
        sub_i = self.translateRange( sub )

        keys = []
        values = []
        if len(sub_i.l_times) > 0:
            keys.append(self.time_name)
            values.append(np.array(sub_i.l_times))
        if len(sub_i.l_lats) > 0:
            keys.append(self.lat_name)
            values.append(np.array(sub_i.l_lats))
        if len(sub_i.l_lons) > 0:
            keys.append(self.lon_name)
            values.append(np.array(sub_i.l_lons))
        if len(sub_i.l_hs) > 0:
            keys.append(self.h_name)
            values.append(np.array(sub_i.l_hs))
            #print(sub_i.l_hs)
        range_dict = {}
        for i in range(len(keys)):
            range_dict[keys[i]] = values[i]

        use_sub = False
        if use_sub:
            rng = self.getRange(sub)
            if SEL:
                ds_sub = self.ds.sel(rng)
            else:
                ds_sub = self.ds.isel(rng)
        else:
            ds_sub = self.ds

        #ds_i = ds_sub.interpolate_na(range_dict, method=order, fill_value='extrapolate', limit=2, keep_attrs=True)
        if order == 'linear':
            ds_i = ds_sub.interp(range_dict,method=order,kwargs={"fill_value": "extrapolate"})
        else:
            ds_i = ds_sub.interp(range_dict,method=order)

        return ds_i.dropna(dim=self.h_name,how='any')

    def getStability( self, sub ):
        if self.t_name is None:
            print("Termperature field required for stability!")
            return
        rng = self.getRange(sub)
        for t in rng[self.time_name]:
            rg = 100000
            ng = 100000
            lat_min = 0
            lon_min = 0
            tot = 0
            ct = 0
            for lat in rng[self.lat_name]:
                for lon in rng[self.lon_name]:
                    values = [t,lat,lon,rng[self.h_name]]
                    keys = [self.time_name,self.lat_name,self.lon_name,self.h_name]
                    range_dict = {}
                    for i in range(len(keys)):
                        range_dict[keys[i]] = values[i]
                    if SEL:
                        ds_sub=self.ds.sel(range_dict)
                    else:
                        ds_sub=self.ds.isel(range_dict)
                    [Ri_min,N2_min,k_min] = self.getRiN2( ds_sub )
                    #print(Ri_min,N2_min,k_min)
                    if ng < N2_min:
                        lat_min = lat
                        lon_min = lon
                        
                    rg = min(rg,Ri_min)
                    ng = min(ng,N2_min)
                    if Ri_min < 0.25:
                        ct += 1
                    tot += 1
            print(t, rg, ng, ct/tot)
            break
        print(self.ds[self.lat_name].values[lat_min],self.ds[self.lon_name].values[lon_min])
        #self.outputProf( None, self.ds[self.lat_name].values[lat_min], self.ds[self.lon_name].values[lon_min], 'stab' )

    def getRiN2( self, prof ):                
        h_name = self.h_name
        if self.h_vary:
            h_name = self.h_vary_name

        u_prof = prof[self.u_name].squeeze().values
        v_prof = prof[self.v_name].squeeze().values
        t_prof = prof[self.t_name].squeeze().values
        # The h_scale division moved out of the loop below so the datum
        # conversion is applied once to the whole column (issue #263); the
        # per-level arithmetic is otherwise unchanged.
        z_prof = prof[h_name].squeeze().values/self.h_scale
        z_prof = self.toGeometric(z_prof,lat=prof[self.lat_name].values)
        nz = len(z_prof)

        Ri_min = 100000
        N2_min = 100000
        k_min  = 0
        for k in range(1,nz-1):
            z0 = z_prof[k  ]
            zm = z_prof[k-1]
            zp = z_prof[k+1]

            dz_inv_m = 1.0/( z0 - zm )
            dz_inv_p = 1.0/( zp - z0 )

            wt_m = (zp - z0)/(zp - zm)
            wt_p = 1.0 - wt_m

            dTdz_m = ( t_prof[k  ] - t_prof[k-1] )*dz_inv_m
            dTdz_p = ( t_prof[k+1] - t_prof[k  ] )*dz_inv_p
            dudz_m = ( u_prof[k  ] - u_prof[k-1] )*dz_inv_m
            dudz_p = ( u_prof[k+1] - u_prof[k  ] )*dz_inv_p
            dvdz_m = ( v_prof[k  ] - v_prof[k-1] )*dz_inv_m
            dvdz_p = ( v_prof[k+1] - v_prof[k  ] )*dz_inv_p

            dTdz = wt_m*dTdz_m + wt_p*dTdz_p
            dudz = wt_m*dudz_m + wt_p*dudz_p
            dvdz = wt_m*dvdz_m + wt_p*dvdz_p

            adb_lapse = 9.80665/1006
            N_sq = ( 9.80665/t_prof[k] )*( dTdz + adb_lapse )
            shear_sq = dudz**2 + dvdz**2

            if shear_sq < 1.0e-10:
               Ri = 999999
            else:
               Ri = N_sq/shear_sq

            if Ri < Ri_min:
                Ri_min = Ri
                k_min  = k
            N2_min = min(N2_min,N_sq)

        return [Ri_min,N2_min,k_min]

    def outputProf( self, time, lat, lon, base_name ):
        sub = Subset(time,None,lat,None,lon,None,None,None)
        try:
            rng = self.getRange(sub)
            if SEL:
                select = self.ds.sel(rng)
            else:
                select = self.ds.isel(rng)
            lat_rel = self.ds[self.lat_name].values[rng[self.lat_name]].squeeze()
            lon_rel = self.ds[self.lon_name].values[rng[self.lon_name]].squeeze()
        except:
            if self.ds[self.lat_name].size != 1 or self.ds[self.lon_name].size != 1:
                print('Unable to write profile!', base_name)
                traceback.print_exc()
                return
            select = self.ds
            lat_rel = self.ds[self.lat_name].values.squeeze()
            lon_rel = self.ds[self.lon_name].values.squeeze()
        # issue #263: the re-wrap must carry the parent's datum -- the
        # selection is a derived dataset with no source token of its own.
        data = Data(select,geopotential=self.geopotential)

        for time_slice in select.groupby(self.time_name):
            time_rel, dst = time_slice
            out_arr = np.zeros((len(self.fields)+1,self.n_hs))
            out_arr[0,:] = data.getHeight(time_rel,lat_rel,lon_rel)
            end = 1
            for field in self.fields:
                out_arr[end,:] = dst[field].values.squeeze()
                end += 1
            with open(str(base_name)+str(lat_rel)+"_"+str(lon_rel)+"_"+str(time_rel)+".out",'w') as f:
                f.write('#')
                if self.h_vary_name is not None:
                    f.write(self.h_vary_name.center(13))
                else:
                    f.write(self.h_name.center(13))
                for field in self.fields:
                    f.write(field.center(13))
                f.write('\n')
                for n in range(0,self.n_hs):
                    for l in range(0,end):
                        f.write('{0:12.5e} '.format(out_arr[l][n]))
                        #f.write('{0:8.4f} '.format(out_arr[l][n]))
                    f.write('\n')

    def contour( self, sub, base_name ):
        if sub.hs[0] is None:
            raise ValueError("ERROR: Contour requires level!")

        if sub.hs[1] is not None:
            average_planes = True
        else:
            average_planes = False

        try:
            rng = self.getRange(sub)
            if SEL:
                select = self.ds.sel(rng)
            else:
                select = self.ds.isel(rng)
        except:
            print('Unable to get range contour!', base_name)
            select = self.ds

        for time_slice in select.groupby(self.time_name):
            time_rel, ds_lev = time_slice

            if average_planes:
                ds_lev = ds_lev.mean(dim=self.h_name)
            #print(ds_lev)

            lons = ds_lev[self.lon_name].values.squeeze()
            lats = ds_lev[self.lat_name].values.squeeze()

            if self.h_vary:
                fields = self.fields + [self.h_vary_name]
                # Get h_vary value
                values = [0,0]
                keys = [self.lat_name,self.lon_name]
                range_dict = {}
                for i in range(len(keys)):
                    range_dict[keys[i]] = values[i]
                ds_z = ds_lev.isel(range_dict)
                z_rel = ds_z[self.h_vary_name].values.squeeze()/self.h_scale
                z_rel = self.toGeometric(z_rel,lat=ds_z[self.lat_name].values)
            else:
                fields = self.fields
                z_rel = ds_lev[self.h_name].values.squeeze()/self.h_scale
                z_rel = self.toGeometric(z_rel)

            if lons.size < 2 or lats.size < 2:
                print("Contour requires more than 1 point!\n lons.size, lat.size =",lons.size,lats.size)
                return

            for field in fields:
                vals = ds_lev[field].values.squeeze()
                if field == self.h_vary_name:
                    vals = vals/self.h_scale
                    # issue #263: plot the height field on the same datum as
                    # the written grid. squeeze() drops the size-1 axes, so
                    # the latitude axis of vals is its position among the
                    # axes that survived.
                    kept = [d for d in ds_lev[field].dims
                            if ds_lev[field].sizes[d] > 1]
                    vals = self.toGeometric(
                        vals,lat=ds_lev[self.lat_name].values,
                        lat_axis=kept.index(self.lat_name)
                        if self.lat_name in kept else None)
                contour_figure(lons, lats, vals,
                               self.lon_name+' ('+self.lon_units+')',
                               self.lat_name+' ('+self.lat_units+')',
                               field + " Contour at "+ str(z_rel) + ' m',
                               str(base_name)+'_'+field+'_'+str(z_rel)+'_'+str(time_rel)+'_contour.png')

    def writeData( self, sub, base_name, write_grid ):
        form = 'f'
        try:
            rng = self.getRange(sub)
            if SEL:
                select = self.ds.sel(rng)
            else:
                select = self.ds.isel(rng)
            select = select.dropna(dim=self.h_name,how='any')
            # issue #263: the re-wrap must carry the parent's datum -- the
            # selection is a derived dataset with no source token of its own.
            data = Data(select,geopotential=self.geopotential)
        except:
            select = self.ds
            data = self
        with open('info.'+str(base_name),'w') as f:
            print(data, file=f)
        if data.h_translate and not data.h_vary:
            # Heights of the standard atmosphere's own law, not of the GLATF
            # geopotential conversion: a product holding this layer states no
            # #gravity law (manual-pipeline.md, the composition column).
            print("NOTE: layer %s: no height variable; its heights are the "
                  "ambiance standard-atmosphere translation of its pressure "
                  "levels, so write column.neutral without --site-gravity"
                  % base_name)

        ds = select.transpose(self.lon_name,self.lat_name,self.h_name,self.time_name)

        if write_grid:
            with open('grid.'+str(base_name),'wb') as f:
                a = array.array(form,ds[self.lon_name].values.flatten(order='F'))
                a.tofile(f)
                a = array.array(form,ds[self.lat_name].values.flatten(order='F'))
                a.tofile(f)
                # Time axis is written in RELATIVE SECONDS (get_wind_header.f later
                # divides by scale_time=3600 -> hours; the solver multiplies back).
                # NEVER write absolute epoch seconds: they overflow the f7.2 header
                # Time[...] field, and merge_wind's block writer
                # (get_wind_header.f get_wind_header()) stops on such an endpoint.
                # See assimilation/reference/background-neutral.md.
                tvals = np.asarray(ds[self.time_name].values)
                if hasattr(inputs, 'date') and isinstance(inputs.date, np.datetime64) and np.issubdtype(tvals.dtype, np.datetime64):
                    times64 = ( tvals - inputs.date ) / np.timedelta64(1, 's')
                elif self.time_scale != 1:
                    times64 = tvals.astype('float64')*3600/self.time_scale
                else:
                    try:
                        times64 = ( tvals - sub.times[0] ) / np.timedelta64(1, 's')
                    except (TypeError, ValueError, IndexError):
                        # fall back to RELATIVE time from the first frame -- never
                        # absolute epoch seconds (which overflow the f7.2 header).
                        if np.issubdtype(tvals.dtype, np.datetime64):
                            times64 = ( tvals - tvals.flat[0] ) / np.timedelta64(1, 's')
                        else:
                            times64 = tvals.astype('float64') - float(tvals.astype('float64').flat[0])
                a = array.array(form,times64.astype(np.float32).flatten(order='F'))
                a.tofile(f)
                if not self.h_vary:
                    zz = data.getHeight(sub.times[0],sub.lats[0],sub.lons[0])
                    a = array.array(form,zz)
                    a.tofile(f)
                else:
                    dat = ds[self.h_vary_name].values
                    if self.h_scale != 1:
                        dat = dat / self.h_scale
                    # The height column merge_wind reads: geopotential ->
                    # geometric here, on each column's own latitude, since
                    # the merge lattice and the solver grid are geometric
                    # altitude (issue #263). The dataset is NOT edited -- ds
                    # keeps the source values, so a re-wrap re-derives the
                    # same h_scale and cannot convert twice.
                    dims = ds[self.h_vary_name].dims
                    dat = self.toGeometric(
                        dat,lat=ds[self.lat_name].values,
                        lat_axis=dims.index(self.lat_name)
                        if self.lat_name in dims else None)
                    if np.isnan(dat).any():
                        print("NAN in grid!")
                        sys.exit()
                    a = array.array(form,dat.flatten(order='F'))
                    a.tofile(f)
#                    for t in tqdm(rng[self.time_name]):
#                        for lat in rng[self.lat_name]:
#                            for lon in rng[self.lon_name]:
#                                values = [t,lat,lon,rng[self.h_name]]
#                                keys = [self.time_name,self.lat_name,self.lon_name,self.h_name]
#                                range_dict = {}
#                                for i in range(len(keys)):
#                                    range_dict[keys[i]] = values[i]
#                                if SEL:
#                                    ds_sub=self.ds.sel(range_dict)[self.h_vary_name].squeeze()
#                                else:
#                                    ds_sub=self.ds.isel(range_dict)[self.h_vary_name].squeeze()
#                                data = ds_sub.values
#                                if self.h_scale != 1:
#                                    data = data/self.h_scale
#                                a = array.array(form,data.flatten())
#                                a.tofile(f)

        with open('background.'+str(base_name), 'wb') as f:

            for time_slice in ds.groupby(self.time_name):
                time, dst = time_slice
                for field in self.fields:
                    data = dst[field].values.squeeze()
                    a = array.array(form,data.flatten(order='F'))
                    a.tofile(f)

#                    for lev in rng[self.h_name]:
#                        for lat in rng[self.lat_name]:
#                            values = [t,lat,rng[self.lon_name],lev]
#                            keys = [self.time_name,self.lat_name,self.lon_name,self.h_name]
#                            range_dict = {}
#                            for i in range(len(keys)):
#                                range_dict[keys[i]] = values[i]
#                            if SEL:
#                                ds_sub=self.ds.sel(range_dict)[field].squeeze()
#                            else:
#                                ds_sub=self.ds.isel(range_dict)[field].squeeze()
#                            data = ds_sub.values
#                            a = array.array(form,data.flatten())
#                            a.tofile(f)


class Subset:
    def __init__(self,time0,time1,lat0,lat1,lon0,lon1,h0,h1):
        # Inputs in form hr/datType, (-90,90), (-180,180), km
        self.times, self.lats, self.lons, self.hs = [None]*2, [None]*2, [None]*2, [None]*2
        self.times[0] = time0
        self.times[1] = time1
        self.lats[0]  = lat0
        self.lats[1]  = lat1
        self.lons[0]  = lon0
        self.lons[1]  = lon1
        self.hs[0]    = h0
        self.hs[1]    = h1
        if self.hs[0] is not None: self.hs[0] *= 1000
        if self.hs[1] is not None: self.hs[1] *= 1000
        self.l_times = []
        self.l_lats = []
        self.l_lons = []
        self.l_hs = []
    def __str__(self):
        if self.l_times is not None:
            return f"Times={self.times}, Lats={self.lats}, Lons={self.lons}, hs={self.hs}\n{self.l_times} {self.l_lats} {self.l_lons} {self.l_hs}\n"
        else:
            return f"Times={self.times}, Lats={self.lats}, Lons={self.lons}, hs={self.hs}\n"
    def setGrid(self,del_time,del_lat,del_lon,del_h):
        self.del_time = del_time
        self.del_lat  = del_lat
        self.del_lon  = del_lon
        self.del_h    = del_h
        if self.del_h is not None: self.del_h *= 1000

        if self.del_time is not None and self.times[0] is not None and self.times[1] is not None:
            n = int((self.times[1]-self.times[0])/self.del_time) + 1
            for i in range(0,n):
                self.l_times.append(self.times[0]+i*self.del_time)
        if self.del_lat is not None and self.lats[0] is not None and self.lats[1] is not None:
            n = int((self.lats[1]-self.lats[0])/self.del_lat) + 1
            for i in range(0,n):
                self.l_lats.append(self.lats[0]+i*self.del_lat)
        if self.del_lon is not None and self.lons[0] is not None and self.lons[1] is not None:
            l0 = self.lons[0]
            l1 = self.lons[1]
            if l0 < 0: l0 += 360
            if l1 < 0: l1 += 360
            n = int((l1 - l0)/self.del_lon) + 1
            for i in range(0,n):
                lon = self.lons[0]+i*self.del_lon
                if lon >= 180: lon -= 360
                self.l_lons.append(lon)
        if self.del_h is not None and self.hs[0] is not None and self.hs[1] is not None:
            n = int((self.hs[1]-self.hs[0])/self.del_h) + 1
            for i in range(0,n):
                self.l_hs.append(self.hs[0]+i*self.del_h)

    def scale(self, time_scale, lat_scale, lon_scale, h_scale ):
        for i, n in enumerate(self.times):
            if self.times[i] is not None and time_scale != 1:
                self.times[i] *= time_scale
        for i, n in enumerate(self.l_times):
            if self.l_times[i] is not None and time_scale != 1:
                self.l_times[i] *= time_scale

        for i, n in enumerate(self.lats):
            if self.lats[i] is not None:
                self.lats[i] *= lat_scale
        for i, n in enumerate(self.l_lats):
            if self.l_lats[i] is not None:
                self.l_lats[i] *= lat_scale

        for i, n in enumerate(self.lons):
            if self.lons[i] is not None:
                self.lons[i] *= lon_scale
        for i, n in enumerate(self.l_lons):
            if self.l_lons[i] is not None:
                self.l_lons[i] *= lon_scale

        for i, n in enumerate(self.hs):
            if self.hs[i] is not None:
                self.hs[i] *= h_scale
        for i, n in enumerate(self.l_hs):
            if self.l_hs[i] is not None:
                self.l_hs[i] *= h_scale

def getUnits( field ):
    # Extract units form xarray attributes
    # Allow datetime without units
    try:
        units = field.attrs['units'].lower()
        return units
    except:
        if len(field.values) == 1:
            val = field.values
        else:
            val = field.values[0]
        if 'time' in field.name.lower() and isinstance(val, (np.datetime64, np.timedelta64)):
            pass
        else:
            print("Could not obtain units: ", field.name, field.attrs)

def findNearestIndex(arr,val):
    # Nearest index of val in array arr
    diff_min = -1.0
    indx_min = -1
    for indx, arr_val in enumerate(arr):
        if not(arr_val is None or np.isnan(arr_val)):
            diff = abs(arr_val-val)
            if diff_min < 0 or diff < diff_min:
                diff_min = diff
                indx_min = indx
    if indx_min < 0:
        raise ValueError("ERROR in nearest index",arr,val)
    return indx_min

def getBoundIndex(arr,val,side):
    # Similar to nearest index, however this routine
    # spans the domain [val[0],val[1]]
    indx_bnd = -1
    diff_hold = 0
    # If descending order, flip side flag
    if len(arr) > 1:
        if arr[0] > arr[1]:
            side = side ^ 1
    for indx, arr_val in enumerate(arr):
        if not(arr_val is None or np.isnan(arr_val)):
            indx_bnd = indx
            diff = val-arr_val
            if diff == 0:
                indx_bnd = indx
                break
            elif (diff<0 and diff_hold>0) or (diff>0 and diff_hold<0):
                if side == 0:
                    indx_bnd = max(indx_bnd-1,1)
                else:
                    indx_bnd = indx
                break
            diff_hold = diff
    if indx_bnd < 0:
        raise ValueError("ERROR in bounds",arr,val)
    return indx_bnd

def extractSub(ds_vals, vals):
    # Retrun the indicies of array ds_vals that span the domain vals
    isub = [None]*2
    if vals[0] is None:
        isub[0] = 0
        isub[1] = len(ds_vals)-1
    else:
        for i, val in enumerate(vals):
            if val is not None:
                isub[i] = getBoundIndex(ds_vals,val,i)
    if isub[0] is None:
        raise ValueError("Extract Error:",ds_vals,vals,isub)
    if isub[1] is None:
        if vals[1] is not None:
            raise ValueError("Extract Error:",ds_vals,vals,isub)
        else:
            isub[1] = isub[0]
#    if isub[0] > isub[1]:
#        tmp = isub[0]
#        isub[0] = isub[1]
#        isub[1] = tmp
    return isub

def addTime( t0, t_add ):
    # Add time with potential different types. datetime64 is preferred.
    if type(t0) is not type(t_add) or (isinstance(t0,(np.timedelta64, np.datetime64)) and not isinstance(t_add, np.timedelta64)):
        try:
            new_time = t0 + np.timedelta64(t_add,'h')
        except:
            if isinstance(t_add, np.datetime64):
                new_time = t_add
            else:
                raise TypeError("Invalid Time Type timedelta64",type(t0),type(t_add),t0,t_add)
    else:
        try:
            new_time = t0 + time
        except:
            raise TypeError("Invalid Time Type",type(t0),type(t_add),t0,t_add)
    return new_time

def contour_figure(lons, lats, vals, xlabel, ylabel, title, out):
    """One diagnostic field figure (Data.contour): the field over (lon, lat), drawn in the
    style main() applied (plot_style.setup_style; issue #678).  Returns `out`."""
    fig, ax = plt.subplots()
    CT = ax.pcolormesh(lons, lats, vals)
    fig.colorbar(CT)
    ax.set_xlabel(S.tex_escape(xlabel, plt.rcParams['text.usetex']))
    ax.set_ylabel(S.tex_escape(ylabel, plt.rcParams['text.usetex']))
    ax.set_title(S.tex_escape(title, plt.rcParams['text.usetex']))
    fig.savefig(out)
    plt.close(fig)
    return out

def timer(time0,action):
    time1 = time.perf_counter()
    print(f"{action} Time: {time1-time0:.6f} seconds")
    time0 = time1
    return time0

# SEL uses data selection via slice. Ordering cannot be modified. Otherwise use indexing
# This should not be used
SEL=False

if __name__ == "__main__":
    main()

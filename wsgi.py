# PythonAnywhere WSGI configuration file
# This file tells PythonAnywhere how to run your Flask app

import sys

# Add your project directory to the Python path
project_home = '/home/dijayberry/curyent'
if project_home not in sys.path:
    sys.path.insert(0, project_home)

# Import the Flask app
from curyent import app as application  # PythonAnywhere expects 'application'

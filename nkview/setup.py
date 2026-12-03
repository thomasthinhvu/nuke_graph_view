# Copyright (C) 2024  Max Wiklund
# Modified (C) 2026  thomasthinhvu
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from setuptools import find_packages, setup

import nkview

setup(
    name="nkview",
    version=nkview.__version__,
    packages=find_packages(),
    package_data={"nkview": ["icons/*.png", "icons/nuke_types/*.png"]},
    include_package_data=True,
    url="https://github.com/thomasthinhvu/nuke_graph_view",
    license="Apache License, Version 2.0",
    author="Max Wiklund, thomasthinhvu",
    author_email="nikashi0511@gmail.com",
    install_requires=[
        "networkx>=2.8",
        "PySide6>=6.4",
    ],
    classifiers=[
        "Development Status :: 4 - Beta",
        "Environment :: X11 Applications :: Qt",
        "Intended Audience :: End Users/Desktop",
        "License :: OSI Approved :: Apache Software License",
        "Natural Language :: English",
        "Operating System :: OS Independent",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Programming Language :: Python :: 3.13",
        "Topic :: Artistic Software",
    ],
    entry_points={"console_scripts": ["nkview = nkview.app:run"]},
    description="Cross-platform standalone Nuke (.nk) node graph viewer and editor.",
)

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

from nuke_parser.doctor import (
    ScriptDiffResult,
    SuspectFinding,
    diffScripts,
    estimateNodeBytes,
    findExpressionReferences,
    scanScript,
)
from nuke_parser.parser import (
    Node,
    ROOT_NODE_CLASSES,
    createNode,
    parseNk,
    parseNkString,
    uniqueNodeName,
    wouldCreateCycle,
)
from nuke_parser.serializer import saveNk, serializeNk, serializeSelection

__version__ = "1.20"

__all__ = [
    "Node",
    "ROOT_NODE_CLASSES",
    "ScriptDiffResult",
    "SuspectFinding",
    "createNode",
    "diffScripts",
    "estimateNodeBytes",
    "findExpressionReferences",
    "parseNk",
    "parseNkString",
    "saveNk",
    "scanScript",
    "serializeNk",
    "serializeSelection",
    "uniqueNodeName",
    "wouldCreateCycle",
]

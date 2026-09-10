"""Generated from the saved visual block program. Edit parameters in Develop."""
from top_view_blocks import run_blocks

TITLE = 'Capture and inspect'
DESCRIPTION = 'A runnable starting point that retains the current camera frame and machine readbacks.'
DEFAULT_INPUT = {}
BLOCK_PROGRAM = {'schema_version': 1,
 'name': 'capture_top_view',
 'title': 'Capture and inspect',
 'blocks': [{'id': 'frame1', 'type': 'capture', 'params': {'label': 'Top view'}}],
 'description': 'A runnable starting point that retains the current camera frame and machine '
                'readbacks.'}

def step(context):
    return run_blocks(context, BLOCK_PROGRAM)

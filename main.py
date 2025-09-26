# server.py - Deploy this to Render
from flask import Flask, request, jsonify
import hashlib
import time
import uuid
from collections import defaultdict, deque
import os
from functools import wraps

app = Flask(__name__)

# In-memory storage (for demo - use Redis/DB for production)
pending_commands = defaultdict(deque)  # agent_id -> commands
command_results = {}  # command_id -> result
active_agents = {}  # agent_id -> last_seen

# Security configuration
SECRET_KEY = os.environ.get('SECRET_KEY', 'your-super-secret-key-here')
ALLOWED_CONTROLLERS = os.environ.get('ALLOWED_CONTROLLERS', 'controller-001').split(',')

def verify_auth(auth_type):
    """Decorator to verify authentication"""
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            # Check secret key
            secret = request.headers.get('X-Secret-Key')
            if not secret or secret != SECRET_KEY:
                return jsonify({'error': 'Invalid secret key'}), 401
            
            # Check authorization header
            auth = request.headers.get('Authorization', '')
            if not auth.startswith(f'{auth_type} '):
                return jsonify({'error': 'Invalid authorization'}), 401
            
            entity_id = auth[len(f'{auth_type} '):]
            
            # Additional checks based on auth type
            if auth_type == 'Controller' and entity_id not in ALLOWED_CONTROLLERS:
                return jsonify({'error': 'Controller not allowed'}), 403
            
            return f(entity_id, *args, **kwargs)
        return wrapper
    return decorator

@app.route('/', methods=['GET'])
def home():
    """Default route - should not reveal anything"""
    return jsonify({'message': 'Service unavailable'}), 503

@app.route('/api/agent/poll', methods=['GET'])
@verify_auth('Agent')
def agent_poll(agent_id):
    """Agent polls for new commands"""
    # Update last seen
    active_agents[agent_id] = time.time()
    
    # Check for pending commands
    if agent_id in pending_commands and pending_commands[agent_id]:
        command_data = pending_commands[agent_id].popleft()
        return jsonify({
            'has_command': True,
            'command': command_data['command'],
            'command_id': command_data['command_id']
        })
    
    return '', 204  # No content

@app.route('/api/agent/result', methods=['POST'])
@verify_auth('Agent')
def agent_result(agent_id):
    """Agent sends command result"""
    try:
        data = request.get_json()
        command_id = data.get('command_id')
        result = data.get('result')
        
        if not command_id or not result:
            return jsonify({'error': 'Missing command_id or result'}), 400
        
        # Store result
        command_results[command_id] = {
            'result': result,
            'timestamp': time.time(),
            'agent_id': agent_id
        }
        
        return jsonify({'success': True})
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/controller/agents', methods=['GET'])
@verify_auth('Controller')
def list_agents(controller_id):
    """List active agents"""
    current_time = time.time()
    active_threshold = 60  # 1 minute
    
    active_list = []
    for agent_id, last_seen in active_agents.items():
        if current_time - last_seen < active_threshold:
            active_list.append({
                'agent_id': agent_id,
                'last_seen': last_seen,
                'status': 'online'
            })
    
    return jsonify({'agents': active_list})

@app.route('/api/controller/command', methods=['POST'])
@verify_auth('Controller')
def send_command(controller_id):
    """Controller sends command to agent"""
    try:
        data = request.get_json()
        agent_id = data.get('agent_id')
        command = data.get('command')
        
        if not agent_id or not command:
            return jsonify({'error': 'Missing agent_id or command'}), 400
        
        # Check if agent is active
        current_time = time.time()
        if (agent_id not in active_agents or 
            current_time - active_agents[agent_id] > 60):
            return jsonify({'error': 'Agent not active'}), 404
        
        # Generate command ID
        command_id = str(uuid.uuid4())
        
        # Queue command for agent
        command_data = {
            'command_id': command_id,
            'command': command,
            'timestamp': current_time,
            'controller_id': controller_id
        }
        
        pending_commands[agent_id].append(command_data)
        
        return jsonify({
            'success': True,
            'command_id': command_id,
            'message': 'Command queued'
        })
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/controller/result/<command_id>', methods=['GET'])
@verify_auth('Controller')
def get_result(controller_id, command_id):
    """Controller gets command result"""
    if command_id in command_results:
        return jsonify({
            'has_result': True,
            'data': command_results[command_id]
        })
    
    return jsonify({'has_result': False})

@app.route('/api/controller/status', methods=['GET'])
@verify_auth('Controller')
def server_status(controller_id):
    """Get server status"""
    current_time = time.time()
    
    return jsonify({
        'server_time': current_time,
        'active_agents': len([
            a for a, t in active_agents.items() 
            if current_time - t < 60
        ]),
        'pending_commands': sum(len(q) for q in pending_commands.values()),
        'stored_results': len(command_results)
    })

# Cleanup old results periodically (basic implementation)
@app.before_request
def cleanup():
    """Clean up old data"""
    current_time = time.time()
    
    # Remove results older than 1 hour
    to_remove = [
        cmd_id for cmd_id, data in command_results.items()
        if current_time - data['timestamp'] > 3600
    ]
    for cmd_id in to_remove:
        del command_results[cmd_id]

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)

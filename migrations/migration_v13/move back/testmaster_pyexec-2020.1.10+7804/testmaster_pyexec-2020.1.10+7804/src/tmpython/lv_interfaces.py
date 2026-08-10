import argparse
import os
import importlib.util
import importlib
import logging
import uuid
import socket
import io
import sys

from pathlib import PureWindowsPath, Path
from struct import Struct


def output_buffering_enabled():
    return isinstance(sys.__stdout__.buffer, io.BufferedWriter)


if sys.version_info.major < 3:
    import thread

    def _bytes(s, _):
        return s
else:
    import _thread as thread
    _bytes = bytes


def init_logger(log_path):

    log_formatter = logging.Formatter("%(asctime)s [%(threadName)-12.12s] [%(levelname)-5.5s]  %(message)s")
    logger = logging.getLogger()

    os.makedirs(log_path, exist_ok=True)

    file_handler = logging.FileHandler("{}/{}.log".format(str(log_path), 'tmpython_' + str(uuid.uuid4()) + '_'))
    file_handler.setFormatter(log_formatter)
    logger.addHandler(file_handler)

    #console_handler = logging.StreamHandler(sys.stdout)
    #console_handler.setFormatter(log_formatter)
    #logger.addHandler(console_handler)

    logger.setLevel(logging.DEBUG)

    return ''


def tm_stmt_call(working_directory, module_name, class_name, host, port, abort_file, params):


    wd = PureWindowsPath(working_directory)
    sys.path.append(str(wd))

    log = logging.getLogger()
    log.debug('Statement call <{}> begin'.format(class_name))
    log.debug('Current working directory: {}'.format(os.getcwd()))
    log.debug('Actual interpreter: {}'.format(sys.executable))
    log.debug('sys.path: {}'.format(sys.path))
    log.debug('sys.base_exec_prefix: {}'.format(sys.base_exec_prefix))
    log.debug('sys.base_prefix: {}'.format(sys.base_prefix))
    log.debug('sys.dllhandle: {}'.format(sys.dllhandle))


    # Check if we have a configured working directory
    os.chdir(str(wd))

    log.debug('New working directory: {}'.format(os.getcwd()))

    # Load module
    log.debug('Loading module <{}>'.format(module_name))
    module = importlib.import_module(module_name)

    log.debug('Retrieving statement class <{}>'.format(class_name))
    statement_class = getattr(module, class_name)
    # Instantiate the class (pass arguments to the constructor, if needed)

    log.debug('Instantiate statement class <{}>'.format(class_name))
    instance = statement_class()

    log.debug("Calling instance {}".format(instance))
    # LV Python node call begin
    result = instance.tm_call(host, port, str(abort_file), params)
    # LV Python node call end

    log.debug('Statement call <{}> end'.format(class_name))

    if instance.execution_error:
        error_status = True
        error_code = 505434
        error_msg = instance.execution_error_msg
    else:
        error_status = False
        error_code = 0
        error_msg = ''

    return result, error_status, error_code, error_msg


if __name__ == "__main__":

    parser = argparse.ArgumentParser(description='Module to provide a python host with ipc support')

    parser.add_argument('logdestination',
                        metavar='l',
                        help='path to the directory the logs are stored in')

    parser.add_argument('-loglevel',
                        default="unknown",
                        help='defines the minimum loglevel')

    args = parser.parse_args()

    encoding = "cp1252"

    ####
    # command type
    # payload length
    _MSG_HEADER = Struct('<LL')

    ####
    # error
    # error_code
    # error_source_length
    # payload_length
    _RESP_HEADER = Struct('<?iLL')

    _TYPE_1_HEADER = Struct('<LLLLLLL')
    interface = "127.0.0.1"
    port = 0

    logdestination = args.logdestination
    if logdestination:
        init_logger(Path(logdestination))

    logger = logging.getLogger()
    logger.debug("Starting TestMaster Python host")
    logger.debug("Output buffering state: {}".format(output_buffering_enabled()))

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:

        logger.debug("Binding interface {}".format(interface))
        s.bind((interface, port))
        connection_info = "{}:{}".format(interface, s.getsockname()[1])
        logger.debug("Start listening on {}".format(connection_info))
        s.listen()
        logger.debug("Printing connection information to stdout: {}".format(connection_info))

        # Print connection information to stdout
        print(connection_info)

        logger.debug("Waiting for incoming connections")
        conn, addr = s.accept()

        with conn:
            logger.debug('Connected by: {}'.format(addr))

            while True:

                data = conn.recv(_MSG_HEADER.size)

                if not data:
                    logger.debug('Connection closed by client')
                    break

                logger.debug("Data received from client")
                command_type, payload_length = _MSG_HEADER.unpack(data)
                payload = conn.recv(payload_length)

                if command_type == 1:
                    logger.debug("Command type 1 received")

                    lengths = _TYPE_1_HEADER.unpack_from(payload, 0)

                    p = []
                    offset = _TYPE_1_HEADER.size
                    for i, v in enumerate(lengths):
                        p.append(payload[offset:offset + v].decode(encoding))
                        offset += v

                    try:
                        result, error_status, error_code, error_msg = tm_stmt_call(Path(p[0]), p[1], p[2], p[3], p[4], Path(p[5]), p[6])
                        err = error_msg.encode(encoding)
                        res = result.encode(encoding)
                    except Exception as e:
                        err = str(e).encode(encoding)
                        error_status = True
                        error_code = 10500
                        res = "".encode(encoding)

                        logger.error("Error executing tm_stmt_call: {}".format(str(e)))

                    logger.debug('Reply: {}'.format(str(res)))

                    conn.sendall(_RESP_HEADER.pack(error_status, error_code, len(err), len(res)) + err + res)

                elif command_type == 0:
                    logger.debug("Command type 0 received")
                    break

                else:
                    logger.error("Command type <{}> is invalid".format(command_type))
                    raise ValueError("Unknown command type {}".format(command_type))

            logger.debug('Session ended')

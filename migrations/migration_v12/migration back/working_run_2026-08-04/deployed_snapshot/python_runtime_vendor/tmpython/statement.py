import threading
import json
import queue
import ctypes
import os
import logging
import traceback

from pprint import pformat

log = logging.getLogger()


class TMPythonStatementJ:

    tm = None
    __thread = None
    __abort_file = None
    execution_error = False
    execution_error_msg = ''

    def __init__(self):
        log.debug('Statement object initialized')
        pass

    def tm_call(self, host, port, abort_file, json_params):

        # Init the TestMaster abort handling
        self.__abort_file = abort_file

        log.debug('Statement execution started with abort signal <{}>'.format(self.__abort_file))

        # init context

        # Prepare the result queue
        result_queue = queue.Queue()
        # Convert the Json string params to dict
        params_in = json.loads(json_params)

        # Prepare the independent statement thread
        self.__thread = TMPythonSTMTThread(args=(self, params_in, result_queue,), kwargs={})
        # Use a daemon thread
        self.__thread.daemon = False

        # Start the statement thread
        self.__thread.start()

        stm_result = None
        # Monitor the abort condition and return the result, if available
        while True:
            try:
                stm_result = result_queue.get(timeout=0.1)
                log.debug('Statement results received. Joining statement thread!')
                # Join the thread in case it was finished gracefully
                self.__thread.join()
                log.debug('Statement thread <{}> joined'.format(self.__thread.thread_id))
                break
            except queue.Empty:
                if self.__check_abort_signal():
                    log.debug('Abort signal received for statement call <{}>'.format(type(self).__name__))
                    # Call the statement abort method. Otherwise abort kill the thread
                    self.__thread.raise_exception()
                    break

        self.execution_error = self.__thread.execution_error
        self.execution_error_msg = self.__thread.execution_error_msg

        # Convert the statement result to a Json string object that is returned to TestMaster
        params_out = json.dumps(stm_result)

        return params_out

    def __check_abort_signal(self):
        # Function to check a sequence abort request. Could be replaced by other implementations.
        aborted = os.path.isfile(self.__abort_file)
        #log.debug("Abort file exists: {}".format(aborted))

        return aborted

    def run(self, params):
        return None


class TMPythonSTMTThread(threading.Thread):
    wrapper_instance = None
    input_params = None
    output_params = None
    result_queue = None
    thread_id = None
    execution_error = False
    execution_error_msg = ''

    def __init__(self, group=None, target=None, name=None, args=(), kwargs=None):
        super(TMPythonSTMTThread, self).__init__(group=group, target=target, name=name)

        self.wrapper_instance = args[0]
        self.input_params = args[1]
        self.result_queue = args[2]

        log.debug('Statement execution thread instance initialized for <{}>'.format(type(self.wrapper_instance).__name__))
        return

    def run(self):

        # Do not print statement inputs to stdout. The TestMaster launcher uses
        # stdout for its connection handshake and does not continuously drain
        # later writes, so repeated calls can fill the pipe and deadlock here.
        # The same input remains available in the TMPython file log below.

        log.debug('<{}> input parameters: {}'.format(type(self.wrapper_instance).__name__, pformat(self.input_params)))

        self.thread_id = self.__get_id()
        log.debug('Statement execution thread <{}> started'.format(self.thread_id))
        # Execute the statement and collect the result

        try:
            # Call the user defined run method
            self.output_params = self.wrapper_instance.run(self.input_params)
        except Exception:
            # Handle excpetion
            msg = traceback.format_exc()
            log.error('Statement execution exception {}'.format(msg))
            self.execution_error = True
            self.execution_error_msg = msg
            self.output_params = {}
        finally:
            pass

        log.debug('Statement execution thread <{}> stopped'.format(self.thread_id))

        log.debug('<{}> output parameters: {}'.format(type(self.wrapper_instance).__name__, pformat(self.output_params)))

        # Return the result as queue element
        self.result_queue.put(self.output_params)

    def __get_id(self):

        # returns id of the respective thread
        if hasattr(self, '_thread_id'):
            return self._thread_id
        for id, thread in threading._active.items():
            if thread is self:
                return id

    def raise_exception(self):
        thread_id = self.__get_id()
        log.debug('Raise exception for thread id <{}>'.format(thread_id))

        res = ctypes.pythonapi.PyThreadState_SetAsyncExc(thread_id, ctypes.py_object(TMSequencerAbort))
        if res > 1:
            ctypes.pythonapi.PyThreadState_SetAsyncExc(thread_id, 0)
            log.debug('Exception raise failure for thread id <{}>'.format(thread_id))


class TMSequencerAbort(Exception):
    def __init__(self):
        super(Exception, self).__init__()


class TMStatementError(Exception):

    def __init__(self, error_code, error_msg = 'Undefined error_msg'):
        self.error_code = error_code
        self.error_msg = error_msg

        super(Exception, self).__init__()

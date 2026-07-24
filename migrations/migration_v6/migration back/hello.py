from tmpython.statement import TMPythonStatementJ

class HelloWorld(TMPythonStatementJ):
    def run(self, params_in):
        param1 = params_in.get("in", None)

        return {"out": "Received input param: {}".format(param1)}
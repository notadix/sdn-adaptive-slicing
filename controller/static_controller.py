from controller.base_controller import SlicingController


class StaticSlicingController(SlicingController):
    DEFAULT_MODE = "static"
    MODE_LOCKED = True

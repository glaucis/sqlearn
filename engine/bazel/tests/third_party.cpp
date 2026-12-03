// One function compiled as third-party code is (BUILD.bazel), with what
// sqlearn's warnings would refuse: an old-style cast.
int third_party_value(double x) {
    return (int)x;
}

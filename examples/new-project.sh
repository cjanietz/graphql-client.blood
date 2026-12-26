#!/bin/sh
# Stage a local sample from this checkout. Only copy the chosen libraries.
set -eu
if [ "$#" -ne 2 ]; then
    echo 'Usage: sh examples/new-project.sh DEST operations|dsl|both' >&2
    exit 2
fi
root=$1
mode=$2
case "$mode" in
    operations) config=graphql-client.json ;;
    dsl) config=selectors.json ;;
    both) config=combined.json ;;
    *) echo "Unknown mode $mode" >&2; exit 2 ;;
esac
mkdir "$root"  # Never write inside an existing application.
app="$root/sample"
mkdir "$app" "$root/pkg"
copy_package() {
    mkdir "$root/pkg/$1"
    for src in "pkg/$1/"*.blood; do
        case "$src" in *_tests.blood) continue ;; esac
        cp "$src" "$root/pkg/$1/"
    done
}
copy_package runtime
members='"pkg/runtime","sample"'
runtime='Dep { name: "graphql_client", caps: [] }'
dsl='Dep { name: "graphql_client_dsl", caps: [] }'
if [ "$mode" != operations ]; then
    copy_package dsl
    members='"pkg/runtime","pkg/dsl","sample"'
fi
case "$mode" in
    operations)
        deps=$runtime
        cp -R tests/fixtures/profile tests/fixtures/operations "$app/"
        cp examples/named.blood.example "$app/named_tests.blood"
        cp examples/mutation.blood.example "$app/mutation_tests.blood"
        cp examples/adapter.blood.example "$app/adapter_tests.blood"
        ;;
    dsl)
        deps=$dsl
        for schema in profile operations; do
            mkdir "$app/$schema"
            cp -R "tests/fixtures/$schema/schema" "$app/$schema/"
        done
        cp examples/projection.blood.example "$app/projection_tests.blood"
        cp examples/selection-mutation.blood.example "$app/mutation_tests.blood"
        ;;
    both)
        deps="$runtime, $dsl"
        cp -R tests/fixtures/combined "$app/"
        cp examples/dates.graphql examples/dates.graphqls "$app/"
        cp examples/combined.blood.example "$app/combined_tests.blood"
        cp examples/combined-dates.blood.example "$app/store_dates.blood"
        ;;
esac
printf 'Workspace { members: [%s] }\n' "$members" > "$root/workspace.blood"
printf 'Package { name: "sample", caps: [], deps: [%s] }\n' "$deps" > "$app/package.blood"
cp "examples/$config" "$app/graphql-client.json"

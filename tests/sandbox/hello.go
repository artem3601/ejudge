package main

import (
	"fmt"
	"sync"
)

func main() {
	var group sync.WaitGroup
	for i := 0; i < 8; i++ {
		group.Add(1)
		go func() {
			defer group.Done()
		}()
	}
	group.Wait()
	fmt.Println("OK")
}
